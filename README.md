# Attack Shark Linux 🦈

Linux battery tray indicator, hardware status monitor, and [Piper](https://github.com/libratbag/piper) / [libratbag](https://github.com/libratbag/libratbag) integration for **Attack Shark** wireless gaming mice (**X6**, **X11**, **X3**, **R1**) and compatible Compx/Beken devices (`1d57:fa60` / `1d57:fa61` / `1d57:fa55`).

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Platform: Linux](https://img.shields.io/badge/Platform-Linux-blue.svg)]()
[![GNOME: Compatible](https://img.shields.io/badge/GNOME%20Shell-Supported-green.svg)]()

---

## Features ✨

* **Dynamic Vector Mouse Icon**: Automatically tints to reflect remaining battery life:
  * 🟢 **Deep Emerald Green** (≥ 70%)
  * 🟢 **Light Mint Green** (50% – 69%)
  * 🟡 **Vibrant Yellow** (25% – 49%)
  * 🟠 **Warning Orange** (15% – 24%)
  * 🔴 **Critical Red** (< 15%)
  * 🔵 **Electric Blue with ⚡ Bolt** (Charging on dock or cable)
  * 🟢 **Emerald Green with ⚡ Bolt** (Fully charged on dock or cable)
  * ⚪ **Muted Gray** (Disconnected / sleep mode)
* **Accurate Battery Percentage**: Correctly decodes the Compx 10-step scaling protocol (fixes the notorious "stuck at 64%" bug).
* **Bidirectional DPI Sync**: Listens for physical DPI button presses, syncs with `ratbagd` / Piper over D-Bus, and lets you switch DPI stages directly from the tray submenu.
* **Desktop Notifications (OSD)**:
  * Notification on DPI stage switch (e.g. `DPI превключен: 1600 DPI (Ниво 2)`).
  * Warning alert when battery drops to or below 15%.
  * Notification when mouse starts charging or returns to battery mode.
* **Clean System Tray / AppIndicator Menu**:
  * Mouse model & active connection mode (`2.4G Wireless` / `USB Кабел`).
  * Real-time battery percentage, charging status, and sleep detection (`Мишката спи` after 90s idle).
  * Current DPI stage & quick-switch submenu.
  * Timestamp of last communication.
* **Persistent Systemd Service**: Seamless autostart on login via `systemd --user`.
* **Piper & Libratbag Support**: Includes `.device` configuration and SVG layout for mouse customization in Piper.

---

## The "64% Battery Bug" Explained 🔍

Many generic scripts incorrectly report **64% battery** when the mouse is fully charged. 

Here is why:
When probing the Compx wireless receiver interface 2 (`0x1d57:0xfa60`), the mouse sends a 5-byte HID interrupt packet:
```text
[0x03, 0x10, 0x40, 0x01, 0x0a]
```
* **Byte 0 (`0x03`)**: Event Report ID.
* **Byte 1 (`0x10`)**: Device / Vendor sub-ID.
* **Byte 2 (`0x40`)**: **Message Opcode** (`0x40` = Battery Status Event).
  * In decimal, `0x40` equals **`64`**! Naive scripts misread Byte 2 as the percentage, permanently locking the display to 64%.
* **Byte 3 (`0x01`)**: Charging status (`1`: Discharging / Battery, `2`: Fully charged on dock, `3`: Charging in progress).
* **Byte 4 (`0x0a` = 10)**: **Actual Battery Level** (transmitted in 10 steps from `0` to `10`, where `10 × 10 = 100%`).

---

## Installation 🚀

### 1. Requirements

On Arch Linux / Manjaro:
```bash
sudo pacman -S python python-gobject python-hidapi libappindicator-gtk3
```

On Ubuntu / Debian / Pop!_OS:
```bash
sudo apt update
sudo apt install python3 python3-gi python3-hid python3-pip gir1.2-appindicator3-0.1
```

On GNOME Shell, ensure you have the [AppIndicator and KStatusNotifierItem Support](https://extensions.gnome.org/extension/615/appindicator-support/) extension enabled.

### 2. Install Attack Shark Linux

Clone the repository and run `install.sh`:
```bash
git clone https://github.com/psyhlo/attack-shark-linux.git
cd attack-shark-linux
./install.sh
```

The installer will:
1. Copy executables to `~/.local/bin/`.
2. Generate SVG vector icon assets in `~/.local/share/attack-shark/icons/`.
3. Set up and start the `systemd` user service (`attack-shark-battery.service`).
4. Display instructions for optional `udev` rules.

To check service status:
```bash
systemctl --user status attack-shark-battery.service
```

---

## Piper & Libratbag Integration 🖱️

[Piper](https://github.com/libratbag/piper) is a popular graphical GTK application for configuring gaming mice on Linux.

* **Piper** communicates over D-Bus with the **`ratbagd`** daemon from [libratbag](https://github.com/libratbag/libratbag).
* Attack Shark driver support is currently developed in **[libratbag PR #1822](https://github.com/libratbag/libratbag/pull/1822)**.

This repository provides:
* [`libratbag/attack-shark-x6.device`](libratbag/attack-shark-x6.device): Device configuration file matching `usb:1d57:fa55`, `usb:1d57:fa60`, and `usb:1d57:fa61`.
* [`libratbag/attack-shark-x6.svg`](libratbag/attack-shark-x6.svg): Interactive vector map for Piper's button binding interface.

See [`libratbag/README.md`](libratbag/README.md) for step-by-step instructions on building libratbag with Attack Shark support.

---

## Uninstallation 🗑️

To remove the application and service:
```bash
./uninstall.sh
```

---

## License 📄

This project is licensed under the GNU General Public License v3.0 - see the [LICENSE](LICENSE) file for details.
