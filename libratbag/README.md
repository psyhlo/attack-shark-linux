# Libratbag & Piper Integration for Attack Shark X6

This directory contains device definition and visual assets for **libratbag** and **Piper**.

## Architecture Overview

* **Piper** (Flatpak / Native) is purely a frontend GUI written in GTK. It does not configure mice directly.
* Piper communicates over the system D-Bus (`org.freedesktop.ratbag1`) with **`ratbagd`**, a background daemon provided by **libratbag**.
* **libratbag** is the C library containing hardware drivers for gaming mice.

## Attack Shark Driver Status in Libratbag

Support for Attack Shark mice (`VID 0x1d57, PID 0xfa60 / 0xfa55`) is currently implemented in:
* **[libratbag Pull Request #1822](https://github.com/libratbag/libratbag/pull/1822)**: *Add Attack Shark driver and Attack Shark X11 Device profile*.

### Files Included Here:
1. `attack-shark-x6.device`: Device profile defining the Attack Shark X6 matching `usb:1d57:fa55`, `usb:1d57:fa60`, and `usb:1d57:fa61`.
2. `attack-shark-x6.svg`: SVG button layout enabling Piper's interactive visual button-mapping interface.

## How to Enable in Libratbag / Piper

Once PR #1822 is merged upstream into `libratbag`, Attack Shark mice will work out of the box in Piper.

### To use it right now on Arch Linux:
1. Clone libratbag with the Attack Shark branch:
   ```bash
   git clone -b feature/add-attackshark-driver https://github.com/kmavrov/libratbag.git
   cd libratbag
   ```
2. Copy `attack-shark-x6.device` to `data/devices/`:
   ```bash
   cp /path/to/attack-shark-linux/libratbag/attack-shark-x6.device data/devices/
   ```
3. Build and install with Meson:
   ```bash
   meson setup build
   ninja -C build
   sudo ninja -C build install
   ```
4. Restart the ratbagd service:
   ```bash
   sudo systemctl restart ratbagd
   ```
5. Launch **Piper** (either host or Flatpak):
   ```bash
   flatpak run org.freedesktop.Piper
   ```
