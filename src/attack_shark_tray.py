#!/usr/bin/env python3
"""
Attack Shark Wireless Gaming Mouse Tray Indicator
Monitors battery level, charging status, and DPI changes via USB HID & libratbag/ratbagd D-Bus.
"""

import os
import sys
import time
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

# Try importing icons module from same directory
try:
    from icons import ensure_icons
except ImportError:
    from src.icons import ensure_icons

APPINDICATOR_ID = 'attack_shark_battery'
VENDOR_ID = 0x1d57
# Supported USB PIDs:
# 0xfa60: 2.4G Wireless Dongle Receiver
# 0xfa61: Attack Shark X6 Wired USB Mode
# 0xfa55: Attack Shark X11 / X3 Wired USB Mode
SUPPORTED_PIDS = [0xfa60, 0xfa61, 0xfa55]
TARGET_INTERFACE = 2

ICONS_DIR = os.path.expanduser('~/.local/share/attack-shark/icons')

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


def send_notification(title: str, message: str, icon: str = "input-mouse", urgency: str = "normal"):
    """Sends a desktop notification using notify-send."""
    try:
        subprocess.Popen([
            "notify-send",
            "-a", "Attack Shark X6",
            "-u", urgency,
            "-i", icon,
            title,
            message
        ])
    except Exception:
        pass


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


def update_ui(indicator, pct, status_code, is_connected=True):
    now_str = datetime.datetime.now().strftime("%H:%M:%S")

    if not is_connected or pct is None:
        label = "--%"
        icon = "mouse_disconnected"
        desc = "Attack Shark X6: Няма връзка с приемника"
        level_text = "Батерия: Неизвестно"
        status_text = "Статус: Приемникът не е открит"
    else:
        is_charging = (status_code == 3)
        is_full = (status_code == 2)

        if is_full:
            prefix = "⚡ "
            status_text = "Статус: Напълно заредена (100%)"
            level_text = "Батерия: 100% (Заредена)"
            label = "⚡ 100%"
        elif is_charging:
            prefix = "⚡ "
            status_text = "Статус: Зареждане..."
            level_text = f"Батерия: Зарежда се ({pct}%)"
            label = "⚡ Зареждане..."
        else:
            prefix = ""
            status_text = "Статус: На батерия"
            level_text = f"Батерия: {pct}%"
            label = f"{pct}%"

        icon = get_battery_icon(pct, is_charging, is_full)
        desc = f"Attack Shark X6: {pct}%"

    GLib.idle_add(indicator.set_label, label, APPINDICATOR_ID)
    GLib.idle_add(indicator.set_icon_full, icon, desc)

    if 'level' in menu_items:
        GLib.idle_add(menu_items['level'].set_label, level_text)
    if 'status' in menu_items:
        GLib.idle_add(menu_items['status'].set_label, status_text)
    if 'time' in menu_items and is_connected and pct is not None:
        GLib.idle_add(menu_items['time'].set_label, f"Последно отчитане: {now_str}")


class RatbagDpiManager:
    """
    Integrates with libratbag / ratbagd over DBus (org.freedesktop.ratbag1).
    Synchronizes sensitivity (DPI) bidirectionally with Piper, ratbagctl, and hardware.
    """
    def __init__(self, on_dpi_changed=None):
        self.on_dpi_changed = on_dpi_changed
        self.bus = None
        self.device_path = None
        self.profile_path = None
        self.resolutions = []  # list of dicts: {'index': int, 'dpi': int, 'path': str, 'is_active': bool}
        self.active_index = None
        self.active_dpi = None
        self.sub_id = None
        self._initial_notified = False

        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._discover()
            self._subscribe()
        except Exception as e:
            print(f"[Ratbag DBus] Init warning: {e}", flush=True)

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
            devices = mgr.get_cached_property('Devices')
            if not devices:
                return

            for dev_path in devices.unpack():
                dev_proxy = Gio.DBusProxy.new_sync(
                    self.bus, Gio.DBusProxyFlags.NONE, None,
                    'org.freedesktop.ratbag1',
                    dev_path,
                    'org.freedesktop.ratbag1.Device',
                    None
                )
                model = dev_proxy.get_cached_property('Model').unpack()
                if any(pid in model for pid in ['1d57:fa60', '1d57:fa61', '1d57:fa55']):
                    self.device_path = dev_path
                    profiles = dev_proxy.get_cached_property('Profiles').unpack()
                    if profiles:
                        self.profile_path = profiles[0]
                        self._load_resolutions()
                    break
        except Exception as e:
            print(f"[Ratbag DBus] Discovery error: {e}", flush=True)

    def _load_resolutions(self):
        if not self.profile_path:
            return
        try:
            prof_proxy = Gio.DBusProxy.new_sync(
                self.bus, Gio.DBusProxyFlags.NONE, None,
                'org.freedesktop.ratbag1',
                self.profile_path,
                'org.freedesktop.ratbag1.Profile',
                None
            )
            res_paths = prof_proxy.get_cached_property('Resolutions').unpack()
            self.resolutions = []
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
                info = {'index': idx, 'dpi': dpi, 'path': r_path, 'is_active': is_active}
                self.resolutions.append(info)
                if is_active:
                    self.active_index = idx
                    self.active_dpi = dpi

            print(f"[Ratbag DBus] Found {len(self.resolutions)} resolutions. Active: {self.active_dpi} DPI (Stage {self.active_index + 1})", flush=True)
            if self.on_dpi_changed and self.active_dpi is not None:
                self.on_dpi_changed(self.active_dpi, self.active_index + 1, notify=False)
        except Exception as e:
            print(f"[Ratbag DBus] Error loading resolutions: {e}", flush=True)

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

    def _on_properties_changed(self, connection, sender, object_path, interface, signal_name, parameters, user_data):
        iface_name, changed_props, invalidated = parameters.unpack()
        if iface_name == 'org.freedesktop.ratbag1.Resolution':
            if 'IsActive' in changed_props and changed_props['IsActive'] is True:
                for r in self.resolutions:
                    if r['path'] == object_path:
                        r['is_active'] = True
                        self.active_index = r['index']
                        self.active_dpi = r['dpi']
                        print(f"[Ratbag DBus] Active DPI changed to: {self.active_dpi} (Stage {self.active_index + 1})", flush=True)
                        if self.on_dpi_changed:
                            self.on_dpi_changed(self.active_dpi, self.active_index + 1, notify=True)
                    else:
                        r['is_active'] = False
            elif 'Resolution' in changed_props:
                new_dpi = changed_props['Resolution']
                for r in self.resolutions:
                    if r['path'] == object_path:
                        r['dpi'] = new_dpi
                        if r.get('is_active'):
                            self.active_dpi = new_dpi
                            print(f"[Ratbag DBus] Active Resolution updated to {new_dpi} DPI", flush=True)
                            if self.on_dpi_changed:
                                self.on_dpi_changed(self.active_dpi, self.active_index + 1, notify=True)

    def set_active_index(self, index):
        if not self.bus or not self.device_path:
            return False
        for r in self.resolutions:
            if r['index'] == index:
                try:
                    r_proxy = Gio.DBusProxy.new_sync(
                        self.bus, Gio.DBusProxyFlags.NONE, None,
                        'org.freedesktop.ratbag1',
                        r['path'],
                        'org.freedesktop.ratbag1.Resolution',
                        None
                    )
                    r_proxy.call_sync('SetActive', None, Gio.DBusCallFlags.NONE, 2000, None)
                    dev_proxy = Gio.DBusProxy.new_sync(
                        self.bus, Gio.DBusProxyFlags.NONE, None,
                        'org.freedesktop.ratbag1',
                        self.device_path,
                        'org.freedesktop.ratbag1.Device',
                        None
                    )
                    dev_proxy.call_sync('Commit', None, Gio.DBusCallFlags.NONE, 2000, None)
                    return True
                except Exception as e:
                    print(f"[Ratbag DBus] Failed to set active resolution: {e}", flush=True)
                    return False
        return False


def handle_dpi_change(dpi_val, stage, notify=True):
    """Updates the UI and sends desktop notification when DPI changes."""
    global is_updating_dpi_ui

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
        self.last_low_warn = 0


def process_hid_packet(data, pid, indicator, dpi_mgr, state):
    report_id = data[0]
    byte1 = data[1]
    event_code = data[2]

    # 1. Battery & Connection Event (0x40 or 0x41)
    if report_id == 0x03 and event_code in (0x40, 0x41):
        status_code = data[3]  # 1: Discharging, 2: Full, 3: Charging
        raw_level = data[4]    # 0..10 (steps of 10%) or 0..100

        if raw_level <= 10:
            pct = raw_level * 10
        else:
            pct = raw_level

        if status_code == 2:  # Fully charged
            pct = 100

        pct = max(0, min(100, pct))
        print(f"[Battery] Device {hex(pid)}: Status {status_code}, Level {pct}%", flush=True)

        with state.lock:
            # Charging status change notifications
            if state.last_status is not None and status_code != state.last_status:
                if status_code == 3:
                    send_notification("Attack Shark X6", f"Зареждане... ({pct}%)", icon="battery-charging")
                elif status_code == 2:
                    send_notification("Attack Shark X6", "Батерията е напълно заредена (100%)", icon="battery-full")

            # Low battery critical warning (every 15 min)
            if status_code == 1 and pct <= 15 and (time.time() - state.last_low_warn > 900):
                state.last_low_warn = time.time()
                send_notification(
                    "Attack Shark X6",
                    f"Ниско ниво на батерията ({pct}%)! Включете кабела или поставете на дока.",
                    icon="battery-low",
                    urgency="critical"
                )

            if pct != state.last_pct or status_code != state.last_status:
                state.last_pct = pct
                state.last_status = status_code
                update_ui(indicator, state.last_pct, state.last_status, is_connected=True)

    # 2. Hardware DPI Cycle Event
    elif report_id == 0x03 and (event_code == 0x10 or (byte1 == 0x10 and 1 <= event_code <= 6)):
        stage = data[3] if event_code == 0x10 else event_code
        if 1 <= stage <= 6:
            dpi_val = DPI_MAP.get(stage, f"Ниво {stage}")
            handle_dpi_change(dpi_val, stage, notify=True)
            if dpi_mgr:
                dpi_mgr.set_active_index(stage - 1)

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

            # If no devices are available at all
            if not current_devices and not active_threads:
                with state.lock:
                    if state.last_pct is not None or state.last_status is not None:
                        state.last_pct = None
                        state.last_status = None
                        update_ui(indicator, None, None, is_connected=False)

        except Exception as e:
            print(f"[Device Supervisor Error] {e}", flush=True)

        time.sleep(1.5)


def main():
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
    dpi_mgr = RatbagDpiManager(on_dpi_changed=handle_dpi_change)

    # Context Menu
    menu = Gtk.Menu()
    item_title = Gtk.MenuItem(label="Attack Shark X6 Wireless")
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

    for stage_num, dpi_val in stages:
        label = f"{dpi_val} DPI (Ниво {stage_num})"
        radio_item = Gtk.RadioMenuItem.new_with_label_from_widget(radio_group, label)
        if radio_group is None:
            radio_group = radio_item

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
