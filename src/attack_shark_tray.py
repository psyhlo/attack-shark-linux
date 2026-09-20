#!/usr/bin/env python3
"""
Attack Shark Wireless Gaming Mouse Tray Indicator
Monitors battery level, charging status, and DPI changes via USB HID.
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
from gi.repository import Gtk, AppIndicator3, GLib

# Try importing icons module from same directory
try:
    from icons import ensure_icons
except ImportError:
    from src.icons import ensure_icons

APPINDICATOR_ID = 'attack_shark_battery'
VENDOR_ID = 0x1d57
PRODUCT_ID = 0xfa60       # 2.4G Dongle receiver
TARGET_INTERFACE = 2

ICONS_DIR = os.path.expanduser('~/.local/share/attack-shark/icons')

# DPI Stage to DPI value mapping (Factory defaults for PixArt PAW3395)
DPI_MAP = {
    1: 800,
    2: 1600,
    3: 2400,
    4: 3200,
    5: 5000,
    6: 26000,
}

menu_items = {}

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

def find_device_path():
    """Finds the HID path for Interface 2 of the Compx/Beken wireless receiver."""
    for dev in hid.enumerate(VENDOR_ID, PRODUCT_ID):
        if dev.get('interface_number') == TARGET_INTERFACE:
            return dev['path']
    return None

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

def update_ui(indicator, pct, status_code, is_connected=True, dpi_str=None):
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
            status_text = "Статус: Напълно заредена (на док)"
        elif is_charging:
            prefix = "⚡ "
            status_text = "Статус: Зареждане..."
        else:
            prefix = ""
            status_text = "Статус: На батерия"

        level_text = f"Батерия: {pct}%"
        label = f"{prefix}{pct}%"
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
    if dpi_str and 'dpi' in menu_items:
        GLib.idle_add(menu_items['dpi'].set_label, f"DPI: {dpi_str}")

def event_listener_loop(indicator):
    last_pct = None
    last_status = None
    last_low_warn = 0

    while True:
        dev_path = find_device_path()
        if not dev_path:
            if last_pct is not None or last_status is not None:
                last_pct = None
                last_status = None
                update_ui(indicator, None, None, is_connected=False)
            time.sleep(2)
            continue

        dev = None
        try:
            dev = hid.device()
            dev.open_path(dev_path)

            while True:
                data = dev.read(64, timeout_ms=1000)
                if data and len(data) >= 5:
                    report_id = data[0]
                    event_code = data[2]

                    # 1. Battery & Connection Event (0x40 or 0x41)
                    if report_id == 0x03 and event_code in (0x40, 0x41):
                        status_code = data[3]  # 1: Discharging, 2: Full, 3: Charging
                        raw_level = data[4]    # 0..10 (steps of 10%) or 0..100

                        if raw_level <= 10:
                            pct = raw_level * 10
                        else:
                            pct = raw_level

                        if status_code == 2:  # Fully charged on dock
                            pct = 100

                        pct = max(0, min(100, pct))

                        # Charging status change notifications
                        if last_status is not None and status_code != last_status:
                            if status_code == 3:
                                send_notification("Attack Shark X6", f"Зареждане... ({pct}%)", icon="battery-charging")
                            elif status_code == 2:
                                send_notification("Attack Shark X6", "Батерията е напълно заредена (100%)", icon="battery-full")

                        # Low battery critical warning (every 15 min)
                        if status_code == 1 and pct <= 15 and (time.time() - last_low_warn > 900):
                            last_low_warn = time.time()
                            send_notification(
                                "Attack Shark X6",
                                f"Ниско ниво на батерията ({pct}%)! Поставете мишката на дока.",
                                icon="battery-low",
                                urgency="critical"
                            )

                        if pct != last_pct or status_code != last_status:
                            last_pct = pct
                            last_status = status_code
                            update_ui(indicator, last_pct, last_status, is_connected=True)

                    # 2. DPI Cycle Event (0x10)
                    elif report_id == 0x03 and event_code == 0x10:
                        stage = data[3]
                        dpi_val = DPI_MAP.get(stage, f"Ниво {stage}")
                        dpi_text = f"{dpi_val} (Ниво {stage})"
                        if 'dpi' in menu_items:
                            GLib.idle_add(menu_items['dpi'].set_label, f"DPI: {dpi_text}")
                        send_notification(
                            "DPI превключен",
                            f"{dpi_val} DPI (Ниво {stage})",
                            icon="input-mouse",
                            urgency="low"
                        )

        except Exception:
            if dev:
                try:
                    dev.close()
                except Exception:
                    pass
            time.sleep(1)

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

    item_dpi = Gtk.MenuItem(label="DPI: 1600 (Ниво 2)")
    item_dpi.set_sensitive(False)
    menu.append(item_dpi)
    menu_items['dpi'] = item_dpi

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

    worker = threading.Thread(target=event_listener_loop, args=(indicator,), daemon=True)
    worker.start()

    Gtk.main()

if __name__ == "__main__":
    main()
