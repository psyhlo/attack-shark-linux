#!/usr/bin/env python3
"""
Attack Shark Wireless Gaming Mouse Tray Indicator
Monitors battery level, charging status, and DPI changes via USB HID & libratbag/ratbagd D-Bus.
"""

import os
import sys
import json
import time
import signal
import datetime
import threading
import subprocess

try:
    import hid
except ImportError:
    print("Error: 'hid' module not found. Install it with: pip install hidapi", file=sys.stderr)
    sys.exit(1)

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('AppIndicator3', '0.1')
from gi.repository import Gtk, AppIndicator3, GLib, Gio

# Try importing icons module from same directory, src/, or ~/.local/share/attack-shark
try:
    from icons import ensure_icons
except ImportError:
    try:
        from src.icons import ensure_icons
    except ImportError:
        sys.path.insert(0, os.path.expanduser('~/.local/share/attack-shark'))
        from icons import ensure_icons

APPINDICATOR_ID = 'attack_shark_battery'
VENDOR_ID = 0x1d57
# Supported USB PIDs:
# 0xfa60: 2.4G Wireless Dongle Receiver
# 0xfa61: Attack Shark X6 Wired USB Mode
# 0xfa55: Attack Shark X11 / X3 Wired USB Mode
SUPPORTED_PIDS = [0xfa60, 0xfa61, 0xfa55]
WIRED_PIDS = {0xfa61, 0xfa55}
PID_LABELS = {
    0xfa60: "2.4G Wireless",
    0xfa61: "USB Кабел",
    0xfa55: "USB Кабел",
}
TARGET_INTERFACE = 2
STALE_TIMEOUT_SEC = 90
BATTERY_DEBOUNCE_SEC = 12.0
FULL_DEBOUNCE_SEC = 30.0
DEBUG = os.environ.get("ATTACK_SHARK_DEBUG") == "1" or "--debug" in sys.argv

ICONS_DIR = os.path.expanduser('~/.local/share/attack-shark/icons')
STATE_FILE = os.path.expanduser('~/.local/share/attack-shark/state.json')

# Fallback DPI Stage to DPI value mapping (Factory defaults for PixArt PAW3395)
DEFAULT_DPI_STAGES = [
    (1, 800),
    (2, 1600),
    (3, 2400),
    (4, 3200),
    (5, 5000),
    (6, 22000),
]
DPI_MAP = dict(DEFAULT_DPI_STAGES)

menu_items = {}
dpi_radio_items = []
is_updating_dpi_ui = False


def debug_log(msg: str):
    if DEBUG:
        print(msg, flush=True)


def send_notification(title: str, message: str, icon: str = "input-mouse", urgency: str = "normal"):
    """Sends a desktop notification using notify-send without leaving zombie processes."""
    def _run():
        try:
            subprocess.run(
                [
                    "notify-send",
                    "-a", "Attack Shark X6",
                    "-u", urgency,
                    "-i", icon,
                    title,
                    message,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def find_all_device_paths():
    """Finds the HID path for Interface 2 of any supported Attack Shark device."""
    found = {}
    for pid in SUPPORTED_PIDS:
        for dev in hid.enumerate(VENDOR_ID, pid):
            if dev.get('interface_number') == TARGET_INTERFACE:
                path = dev['path']
                if path not in found:
                    found[path] = pid
    return found


def get_battery_icon(percentage, is_charging, is_full):
    if percentage is None:
        return "mouse_disconnected"
    if is_full:
        return "mouse_charging_full"
    if is_charging:
        return "mouse_charging"
    if percentage >= 70:
        return "mouse_full"
    if percentage >= 50:
        return "mouse_good"
    if percentage >= 25:
        return "mouse_medium"
    if percentage >= 15:
        return "mouse_low"
    return "mouse_critical"


def update_ui(indicator, pct, status_code, pid=None, is_connected=True, is_stale=False):
    now_str = datetime.datetime.now().strftime("%H:%M:%S")
    conn_label = PID_LABELS.get(pid, "2.4G Wireless")

    if not is_connected or pct is None:
        label = "--%"
        icon = "mouse_disconnected"
        desc = "Attack Shark X6: Няма връзка с приемника"
        level_text = "Батерия: Неизвестно"
        status_text = "Статус: Приемникът не е открит"
    elif is_stale:
        label = f"{pct}%"
        icon = "mouse_disconnected"
        desc = f"Attack Shark X6: Неактивна ({pct}%)"
        level_text = f"Батерия: {pct}% (последно)"
        status_text = f"Статус: Мишката спи ({conn_label})"
    else:
        is_charging = (status_code in (2, 3)) or (pid in WIRED_PIDS)
        is_full = (status_code == 2)

        if is_charging:
            if is_full:
                label = f"⚡ {pct}%"
                level_text = f"Батерия: {pct}% (Заредена)"
                status_text = f"Статус: Напълно заредена ({conn_label})"
                desc = f"Attack Shark X6: {pct}% (Заредена)"
            else:
                label = "⚡"
                level_text = f"Батерия: {pct}% (Зарежда се)"
                status_text = f"Статус: Зареждане ({conn_label})"
                desc = f"Attack Shark X6: {pct}% (Зареждане)"
        else:
            label = f"{pct}%"
            level_text = f"Батерия: {pct}%"
            status_text = f"Статус: На батерия ({conn_label})"
            desc = f"Attack Shark X6: {pct}%"

        icon = get_battery_icon(pct, is_charging, is_full)

    def _apply():
        indicator.set_label(label, APPINDICATOR_ID)
        indicator.set_icon_full(icon, desc)
        if 'level' in menu_items:
            menu_items['level'].set_label(level_text)
        if 'status' in menu_items:
            menu_items['status'].set_label(status_text)
        if 'time' in menu_items and is_connected and pct is not None and not is_stale:
            menu_items['time'].set_label(f"Последно отчитане: {now_str}")

    GLib.idle_add(_apply)


class RatbagDpiManager:
    """
    Integrates with libratbag / ratbagd over DBus (org.freedesktop.ratbag1).
    Synchronizes sensitivity (DPI) bidirectionally with Piper, ratbagctl, and hardware.
    Supports multiple simultaneous connection modes (e.g. 2.4G dongle + wired USB).
    """
    def __init__(self, on_dpi_changed=None, on_resolutions_updated=None):
        self.on_dpi_changed = on_dpi_changed
        self.on_resolutions_updated = on_resolutions_updated
        self.bus = None
        self.devices = {}  # pid (int) -> {'dev_path', 'profile_path', 'resolutions', 'active_index', 'active_dpi'}
        self.path_to_pid = {}  # resolution object_path -> pid
        self.preferred_pid = None
        self.desired_index = self._load_saved_dpi_index()
        self.sub_id = None
        self._suppressed_notify = {}  # (pid, index) -> monotonic expiry

        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._discover()
            self._subscribe()
        except Exception as e:
            print(f"[Ratbag DBus] Init warning: {e}", flush=True)

    @staticmethod
    def _load_saved_dpi_index():
        try:
            with open(STATE_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            idx = data.get('dpi_index')
            return idx if isinstance(idx, int) and 0 <= idx < 6 else None
        except Exception:
            return None

    @staticmethod
    def _save_dpi_index(index):
        try:
            os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
            with open(STATE_FILE, 'w', encoding='utf-8') as f:
                json.dump({'dpi_index': index}, f)
        except Exception as e:
            debug_log(f"[State] Failed to save DPI index: {e}")

    def has_device(self):
        return bool(self.devices)

    def set_preferred_pid(self, pid):
        if pid in self.devices and self.preferred_pid != pid:
            self.preferred_pid = pid
            dev = self.devices[pid]
            if self.desired_index is not None and dev['active_index'] != self.desired_index:
                self._apply_index_to_device(pid, dev, self.desired_index, suppress_notify=True)
            if self.on_resolutions_updated:
                self.on_resolutions_updated(dev['resolutions'], dev['active_index'])
            if self.on_dpi_changed and dev['active_dpi'] is not None and dev['active_index'] is not None:
                self.on_dpi_changed(dev['active_dpi'], dev['active_index'] + 1, notify=False)

    def get_active_device(self):
        if not self.devices:
            return None
        if self.preferred_pid in self.devices:
            return self.devices[self.preferred_pid]
        for pid in (0xfa61, 0xfa55, 0xfa60):
            if pid in self.devices:
                return self.devices[pid]
        return next(iter(self.devices.values()))

    @property
    def resolutions(self):
        dev = self.get_active_device()
        return dev['resolutions'] if dev else []

    @property
    def active_index(self):
        dev = self.get_active_device()
        return dev['active_index'] if dev else None

    @property
    def active_dpi(self):
        dev = self.get_active_device()
        return dev['active_dpi'] if dev else None

    def get_dpi_for_stage(self, stage):
        idx = stage - 1
        for r in self.resolutions:
            if r['index'] == idx:
                return r['dpi']
        return DPI_MAP.get(stage, f"Ниво {stage}")

    def _parse_pid(self, model_str):
        for pid in SUPPORTED_PIDS:
            if f"1d57:{pid:04x}" in model_str.lower():
                return pid
        return None

    def _discover(self):
        if not self.bus:
            return
        try:
            mgr = Gio.DBusProxy.new_sync(
                self.bus, Gio.DBusProxyFlags.NONE, None,
                'org.freedesktop.ratbag1',
                '/org/freedesktop/ratbag1',
                'org.freedesktop.ratbag1.Manager',
                None
            )
            devices_var = mgr.get_cached_property('Devices')
            self.devices = {}
            self.path_to_pid = {}
            if not devices_var:
                return

            for dev_path in devices_var.unpack():
                dev_proxy = Gio.DBusProxy.new_sync(
                    self.bus, Gio.DBusProxyFlags.NONE, None,
                    'org.freedesktop.ratbag1',
                    dev_path,
                    'org.freedesktop.ratbag1.Device',
                    None
                )
                model_var = dev_proxy.get_cached_property('Model')
                if not model_var:
                    continue
                pid = self._parse_pid(model_var.unpack())
                if pid is not None:
                    profiles_var = dev_proxy.get_cached_property('Profiles')
                    profiles = profiles_var.unpack() if profiles_var else []
                    if profiles:
                        self._load_resolutions(pid, dev_path, profiles[0])

            if self.desired_index is not None:
                for dev_pid, d in list(self.devices.items()):
                    if d['active_index'] != self.desired_index:
                        print(
                            f"[Ratbag DBus] Restoring saved DPI stage {self.desired_index + 1} on {hex(dev_pid)}",
                            flush=True
                        )
                        self._apply_index_to_device(dev_pid, d, self.desired_index, suppress_notify=True)

            dev = self.get_active_device()
            if dev:
                if self.on_resolutions_updated:
                    self.on_resolutions_updated(dev['resolutions'], dev['active_index'])
                if self.on_dpi_changed and dev['active_dpi'] is not None and dev['active_index'] is not None:
                    self.on_dpi_changed(dev['active_dpi'], dev['active_index'] + 1, notify=False)
        except Exception as e:
            print(f"[Ratbag DBus] Discovery error: {e}", flush=True)

    def _load_resolutions(self, pid, dev_path, profile_path):
        try:
            prof_proxy = Gio.DBusProxy.new_sync(
                self.bus, Gio.DBusProxyFlags.NONE, None,
                'org.freedesktop.ratbag1',
                profile_path,
                'org.freedesktop.ratbag1.Profile',
                None
            )
            res_paths = prof_proxy.get_cached_property('Resolutions').unpack()
            resolutions = []
            active_index = None
            active_dpi = None
            for r_path in res_paths:
                r_proxy = Gio.DBusProxy.new_sync(
                    self.bus, Gio.DBusProxyFlags.NONE, None,
                    'org.freedesktop.ratbag1',
                    r_path,
                    'org.freedesktop.ratbag1.Resolution',
                    None
                )
                idx = r_proxy.get_cached_property('Index').unpack()
                dpi = r_proxy.get_cached_property('Resolution').unpack()
                is_active = r_proxy.get_cached_property('IsActive').unpack()
                resolutions.append({'index': idx, 'dpi': dpi, 'path': r_path, 'is_active': is_active})
                self.path_to_pid[r_path] = pid
                if is_active:
                    active_index = idx
                    active_dpi = dpi

            self.devices[pid] = {
                'dev_path': dev_path,
                'profile_path': profile_path,
                'resolutions': resolutions,
                'active_index': active_index,
                'active_dpi': active_dpi,
            }
            if active_dpi is not None and active_index is not None:
                print(
                    f"[Ratbag DBus] {hex(pid)}: {len(resolutions)} resolutions. "
                    f"Active: {active_dpi} DPI (Stage {active_index + 1})",
                    flush=True
                )
        except Exception as e:
            print(f"[Ratbag DBus] Error loading resolutions for {hex(pid)}: {e}", flush=True)

    def _subscribe(self):
        if not self.bus:
            return
        self.sub_id = self.bus.signal_subscribe(
            'org.freedesktop.ratbag1',
            'org.freedesktop.DBus.Properties',
            'PropertiesChanged',
            None,
            None,
            Gio.DBusSignalFlags.NONE,
            self._on_properties_changed,
            None
        )

    def _is_notify_suppressed(self, pid, index):
        expiry = self._suppressed_notify.pop((pid, index), 0)
        return time.monotonic() < expiry

    def _on_properties_changed(self, connection, sender, object_path, interface, signal_name, parameters, user_data):
        iface_name, changed_props, _invalidated = parameters.unpack()

        if iface_name == 'org.freedesktop.ratbag1.Manager' and 'Devices' in changed_props:
            self._discover()
            return

        if iface_name == 'org.freedesktop.ratbag1.Resolution':
            pid = self.path_to_pid.get(object_path)
            if pid not in self.devices:
                return
            dev = self.devices[pid]
            is_current_dev = (dev is self.get_active_device())

            if 'IsActive' in changed_props and changed_props['IsActive'] is True:
                for r in dev['resolutions']:
                    if r['path'] == object_path:
                        r['is_active'] = True
                        dev['active_index'] = r['index']
                        dev['active_dpi'] = r['dpi']
                        notify = not self._is_notify_suppressed(pid, r['index'])
                        if notify:
                            self.desired_index = r['index']
                            self._save_dpi_index(r['index'])
                        if is_current_dev:
                            debug_log(f"[Ratbag DBus] Active DPI changed to: {r['dpi']} (Stage {r['index'] + 1})")
                            if self.on_dpi_changed:
                                self.on_dpi_changed(r['dpi'], r['index'] + 1, notify=notify)
                    else:
                        r['is_active'] = False
            elif 'Resolution' in changed_props:
                new_dpi = changed_props['Resolution']
                for r in dev['resolutions']:
                    if r['path'] == object_path:
                        r['dpi'] = new_dpi
                        if is_current_dev and self.on_resolutions_updated:
                            self.on_resolutions_updated(dev['resolutions'], dev['active_index'])
                        if r.get('is_active'):
                            dev['active_dpi'] = new_dpi
                            if is_current_dev:
                                debug_log(f"[Ratbag DBus] Active Resolution updated to {new_dpi} DPI")
                                if self.on_dpi_changed:
                                    self.on_dpi_changed(new_dpi, dev['active_index'] + 1, notify=True)

    def _apply_index_to_device(self, target_pid, dev, index, suppress_notify=False):
        for r in dev['resolutions']:
            if r['index'] == index:
                try:
                    if suppress_notify:
                        self._suppressed_notify[(target_pid, index)] = time.monotonic() + 2.0
                    r_proxy = Gio.DBusProxy.new_sync(
                        self.bus, Gio.DBusProxyFlags.NONE, None,
                        'org.freedesktop.ratbag1',
                        r['path'],
                        'org.freedesktop.ratbag1.Resolution',
                        None
                    )
                    r_proxy.call_sync('SetActive', None, Gio.DBusCallFlags.NONE, 2000, None)
                    try:
                        r_proxy.call_sync('SetDefault', None, Gio.DBusCallFlags.NONE, 2000, None)
                    except Exception:
                        pass
                    dev_proxy = Gio.DBusProxy.new_sync(
                        self.bus, Gio.DBusProxyFlags.NONE, None,
                        'org.freedesktop.ratbag1',
                        dev['dev_path'],
                        'org.freedesktop.ratbag1.Device',
                        None
                    )
                    dev_proxy.call_sync('Commit', None, Gio.DBusCallFlags.NONE, 2000, None)
                    dev['active_index'] = index
                    dev['active_dpi'] = r['dpi']
                    return True
                except Exception as e:
                    print(f"[Ratbag DBus] Failed to set active resolution on {hex(target_pid)}: {e}", flush=True)
                    return False
        return False

    def set_active_index(self, index, preferred_pid=None, suppress_notify=False):
        if not self.bus or not self.devices:
            return False
        self.desired_index = index
        self._save_dpi_index(index)
        primary_dev = self.devices.get(preferred_pid) if preferred_pid in self.devices else self.get_active_device()
        any_ok = False
        for dev_pid, dev in list(self.devices.items()):
            is_primary = (dev is primary_dev)
            if self._apply_index_to_device(dev_pid, dev, index, suppress_notify=(suppress_notify or not is_primary)):
                any_ok = True
        return any_ok


def update_dpi_submenu_labels(resolutions, active_index):
    """Updates DPI radio menu item labels and sensitivity when ratbagd data changes."""
    global is_updating_dpi_ui

    def _update():
        global is_updating_dpi_ui
        is_updating_dpi_ui = True
        try:
            for r in resolutions:
                idx = r['index']
                if 0 <= idx < len(dpi_radio_items):
                    item = dpi_radio_items[idx]
                    item.set_label(f"{r['dpi']} DPI (Ниво {idx + 1})")
                    item.set_sensitive(True)
                    if active_index == idx and not item.get_active():
                        item.set_active(True)
        finally:
            is_updating_dpi_ui = False

    GLib.idle_add(_update)


def handle_dpi_change(dpi_val, stage, notify=True):
    """Updates the UI and sends desktop notification when DPI changes."""
    def _update():
        global is_updating_dpi_ui
        is_updating_dpi_ui = True
        try:
            dpi_text = f"{dpi_val} (Ниво {stage})"
            if 'dpi' in menu_items:
                menu_items['dpi'].set_label(f"DPI: {dpi_text}")

            # Update radio items selection in submenu
            if 0 <= (stage - 1) < len(dpi_radio_items):
                target_radio = dpi_radio_items[stage - 1]
                if not target_radio.get_active():
                    target_radio.set_active(True)
        finally:
            is_updating_dpi_ui = False

    GLib.idle_add(_update)

    if notify:
        send_notification(
            "DPI превключен",
            f"{dpi_val} DPI (Ниво {stage})",
            icon="input-mouse",
            urgency="low"
        )


class BatteryState:
    def __init__(self):
        self.lock = threading.Lock()
        self.last_pct = None
        self.last_status = None
        self.last_pid = None
        self.last_low_warn = 0
        self.last_ui_time = 0.0
        self.last_packet_by_pid = {}  # pid -> monotonic timestamp
        self.high_res_pids = set()    # pids observed sending > 10 (0..100 scale)
        self.is_stale = False
        self.pending_pct = None
        self.pending_pct_since = 0.0
        self.full_since = None


def process_hid_packet(data, pid, indicator, dpi_mgr, state):
    report_id = data[0]
    byte1 = data[1]
    event_code = data[2]
    now = time.monotonic()

    # 1. Battery & Connection Event (0x40 or 0x41)
    if report_id == 0x03 and event_code in (0x40, 0x41):
        status_code = data[3]  # 1: Discharging, 2: Full, 3: Charging
        raw_level = data[4]    # 0..10 (steps of 10%) or 0..100

        with state.lock:
            state.last_packet_by_pid[pid] = now

            # If a wired device is actively reporting, ignore secondary 2.4G dongle packets
            if pid not in WIRED_PIDS:
                wired_active = any(
                    (now - state.last_packet_by_pid.get(wp, 0)) < 10.0
                    for wp in WIRED_PIDS
                )
                if wired_active:
                    return

            if raw_level > 10:
                state.high_res_pids.add(pid)

            if pid in state.high_res_pids:
                pct = raw_level
            elif raw_level <= 10:
                pct = raw_level * 10
            else:
                pct = raw_level

            pct = max(0, min(100, pct))
            is_charging = (status_code in (2, 3)) or (pid in WIRED_PIDS)
            was_charging = (
                (state.last_status in (2, 3)) or (state.last_pid in WIRED_PIDS)
                if state.last_status is not None
                else False
            )

            # Debounce Status 2 (Full) to avoid premature "100% charged" alerts
            if status_code == 2:
                if state.full_since is None:
                    state.full_since = now
                if (now - state.full_since) < FULL_DEBOUNCE_SEC:
                    status_code = 3
            else:
                state.full_since = None

            # Hysteresis on discharging battery % to filter 10-step voltage oscillation
            if state.last_pct is None or was_charging != is_charging or abs(pct - state.last_pct) >= 20:
                state.pending_pct = None
            elif not is_charging and pct != state.last_pct:
                if pct != state.pending_pct:
                    state.pending_pct = pct
                    state.pending_pct_since = now
                    pct = state.last_pct
                elif (now - state.pending_pct_since) < BATTERY_DEBOUNCE_SEC:
                    pct = state.last_pct
                else:
                    state.pending_pct = None
            else:
                state.pending_pct = None

            changed = (
                pct != state.last_pct
                or status_code != state.last_status
                or pid != state.last_pid
                or state.is_stale
            )
            if changed:
                print(
                    f"[Battery] Device {hex(pid)}: Status {status_code}, Level {pct}% (charging={is_charging})",
                    flush=True
                )
            else:
                debug_log(
                    f"[Battery] Device {hex(pid)}: Status {status_code}, Level {pct}% (charging={is_charging})"
                )

            if state.last_status is not None and was_charging != is_charging:
                if is_charging:
                    if status_code == 2:
                        send_notification("Attack Shark X6", f"Напълно заредена ({pct}%)", icon="battery-full-charged")
                    else:
                        send_notification("Attack Shark X6", "Зареждане...", icon="battery-charging")
                else:
                    send_notification("Attack Shark X6", f"Режим на батерия ({pct}%)", icon="input-mouse")
            elif state.last_status is not None and state.last_status != 2 and status_code == 2:
                send_notification("Attack Shark X6", f"Напълно заредена ({pct}%)", icon="battery-full-charged")

            # Low battery critical warning (every 15 min)
            if not is_charging and pct <= 15 and (time.time() - state.last_low_warn > 900):
                state.last_low_warn = time.time()
                send_notification(
                    "Attack Shark X6",
                    f"Ниско ниво на батерията ({pct}%)! Включете кабела или поставете на дока.",
                    icon="battery-low",
                    urgency="critical"
                )

            # Refresh UI on state change or every 10s so "Последно отчитане" stays current
            if changed or (now - state.last_ui_time >= 10.0):
                state.last_pct = pct
                state.last_status = status_code
                state.last_pid = pid
                state.is_stale = False
                state.last_ui_time = now
                update_ui(indicator, state.last_pct, state.last_status, pid=pid, is_connected=True, is_stale=False)

        if dpi_mgr:
            GLib.idle_add(dpi_mgr.set_preferred_pid, pid)

    # 2. Hardware DPI Cycle Event
    elif report_id == 0x03 and (event_code == 0x10 or (byte1 == 0x10 and 1 <= event_code <= 6)):
        stage = data[3] if event_code == 0x10 else event_code
        if 1 <= stage <= 6:
            dpi_val = dpi_mgr.get_dpi_for_stage(stage) if dpi_mgr else DPI_MAP.get(stage, f"Ниво {stage}")
            handle_dpi_change(dpi_val, stage, notify=True)
            if dpi_mgr:
                GLib.idle_add(lambda s=stage - 1, p=pid: (dpi_mgr.set_active_index(s, p, True), False)[1])

    # 3. Receiver Command Acknowledgement (0x50)
    elif report_id == 0x03 and event_code == 0x50:
        pass


def device_reader_worker(path, pid, indicator, dpi_mgr, state, stop_event):
    dev = None
    try:
        dev = hid.device()
        dev.open_path(path)
        print(f"[HID] Opened device {hex(pid)} at {path}", flush=True)
        while not stop_event.is_set():
            data = dev.read(64, timeout_ms=1000)
            if data and len(data) >= 5:
                process_hid_packet(data, pid, indicator, dpi_mgr, state)
    except Exception as e:
        print(f"[HID] Device {hex(pid)} ({path}) disconnected or error: {e}", flush=True)
    finally:
        if dev:
            try:
                dev.close()
            except Exception:
                pass


def event_listener_loop(indicator, dpi_mgr):
    state = BatteryState()
    active_threads = {}  # path: (thread, stop_event)

    while True:
        try:
            current_devices = find_all_device_paths()

            # Clean up dead threads
            dead_paths = [p for p, (t, _) in active_threads.items() if not t.is_alive()]
            for p in dead_paths:
                del active_threads[p]

            # Start worker for any newly connected device
            for path, pid in current_devices.items():
                if path not in active_threads:
                    stop_ev = threading.Event()
                    t = threading.Thread(
                        target=device_reader_worker,
                        args=(path, pid, indicator, dpi_mgr, state, stop_ev),
                        daemon=True
                    )
                    t.start()
                    active_threads[path] = (t, stop_ev)

            now = time.monotonic()
            with state.lock:
                # If no devices are available at all
                if not current_devices and not active_threads:
                    if state.last_pct is not None or state.last_status is not None:
                        state.last_pct = None
                        state.last_status = None
                        state.last_pid = None
                        state.is_stale = False
                        update_ui(indicator, None, None, is_connected=False)
                # Dongle is present, but mouse has stopped sending packets (asleep/off)
                elif state.last_pid is not None and not state.is_stale:
                    last_seen = state.last_packet_by_pid.get(state.last_pid, 0)
                    if last_seen and (now - last_seen > STALE_TIMEOUT_SEC):
                        state.is_stale = True
                        update_ui(
                            indicator,
                            state.last_pct,
                            state.last_status,
                            pid=state.last_pid,
                            is_connected=True,
                            is_stale=True,
                        )

        except Exception as e:
            print(f"[Device Supervisor Error] {e}", flush=True)

        time.sleep(1.5)


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    ensure_icons(ICONS_DIR)

    indicator = AppIndicator3.Indicator.new(
        APPINDICATOR_ID,
        "mouse_disconnected",
        AppIndicator3.IndicatorCategory.HARDWARE
    )
    indicator.set_icon_theme_path(ICONS_DIR)
    indicator.set_status(AppIndicator3.IndicatorStatus.ACTIVE)
    indicator.set_label("--%", APPINDICATOR_ID)

    # Initialize Ratbag DBus manager
    dpi_mgr = RatbagDpiManager(
        on_dpi_changed=handle_dpi_change,
        on_resolutions_updated=update_dpi_submenu_labels,
    )

    # Context Menu
    menu = Gtk.Menu()
    item_title = Gtk.MenuItem(label="Attack Shark X6")
    item_title.set_sensitive(False)
    menu.append(item_title)

    sep1 = Gtk.SeparatorMenuItem()
    menu.append(sep1)

    item_level = Gtk.MenuItem(label="Батерия: --%")
    item_level.set_sensitive(False)
    menu.append(item_level)
    menu_items['level'] = item_level

    item_status = Gtk.MenuItem(label="Статус: Изчакване...")
    item_status.set_sensitive(False)
    menu.append(item_status)
    menu_items['status'] = item_status

    # Initial DPI values
    current_dpi = dpi_mgr.active_dpi if dpi_mgr.active_dpi is not None else 1600
    current_stage = (dpi_mgr.active_index + 1) if dpi_mgr.active_index is not None else 2

    # DPI menu item with submenu for fast switching
    item_dpi = Gtk.MenuItem(label=f"DPI: {current_dpi} (Ниво {current_stage})")
    menu_items['dpi'] = item_dpi

    dpi_submenu = Gtk.Menu()
    radio_group = None

    # Populate DPI stages in submenu
    stages = []
    if dpi_mgr.resolutions:
        for r in dpi_mgr.resolutions:
            stages.append((r['index'] + 1, r['dpi']))
    else:
        stages = DEFAULT_DPI_STAGES

    has_ratbag = dpi_mgr.has_device()
    for stage_num, dpi_val in stages:
        label = f"{dpi_val} DPI (Ниво {stage_num})"
        radio_item = Gtk.RadioMenuItem.new_with_label_from_widget(radio_group, label)
        if radio_group is None:
            radio_group = radio_item

        radio_item.set_sensitive(has_ratbag)
        dpi_radio_items.append(radio_item)

        if stage_num == current_stage:
            radio_item.set_active(True)

        def make_toggled_handler(s_idx):
            def _handler(widget):
                if widget.get_active() and not is_updating_dpi_ui:
                    dpi_mgr.set_active_index(s_idx)
            return _handler

        radio_item.connect('toggled', make_toggled_handler(stage_num - 1))
        dpi_submenu.append(radio_item)

    item_dpi.set_submenu(dpi_submenu)
    menu.append(item_dpi)

    item_time = Gtk.MenuItem(label="Последно отчитане: --")
    item_time.set_sensitive(False)
    menu.append(item_time)
    menu_items['time'] = item_time

    sep2 = Gtk.SeparatorMenuItem()
    menu.append(sep2)

    item_quit = Gtk.MenuItem(label="Изход")
    item_quit.connect('activate', lambda _: Gtk.main_quit())
    menu.append(item_quit)

    menu.show_all()
    indicator.set_menu(menu)

    # Launch HID listener worker thread
    worker = threading.Thread(target=event_listener_loop, args=(indicator, dpi_mgr), daemon=True)
    worker.start()

    Gtk.main()


if __name__ == "__main__":
    main()
