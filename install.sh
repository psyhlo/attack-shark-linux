#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Attack Shark Linux Indicator Installer ==="

# 1. Create directories
mkdir -p "$HOME/.local/bin"
mkdir -p "$HOME/.local/share/attack-shark/icons"
mkdir -p "$HOME/.config/systemd/user"

# 2. Copy scripts
echo "[1/4] Installing application scripts..."
cp "$SCRIPT_DIR/src/attack_shark_tray.py" "$HOME/.local/bin/attack_shark_tray.py"
cp "$SCRIPT_DIR/src/icons.py" "$HOME/.local/share/attack-shark/icons.py"
rm -f "$HOME/.local/bin/icons.py"
chmod +x "$HOME/.local/bin/attack_shark_tray.py"

# Maintain backward compatibility with existing ~/.local/bin/attack_shark_battery.py
ln -sf "$HOME/.local/bin/attack_shark_tray.py" "$HOME/.local/bin/attack_shark_battery.py"

# 3. Generate icons
echo "[2/4] Generating SVG icon theme..."
python3 "$HOME/.local/share/attack-shark/icons.py" "$HOME/.local/share/attack-shark/icons"

# 4. Install systemd user service
echo "[3/4] Setting up systemd user service..."
cp "$SCRIPT_DIR/attack-shark-battery.service" "$HOME/.config/systemd/user/attack-shark-battery.service"
systemctl --user daemon-reload
systemctl --user enable attack-shark-battery.service
systemctl --user restart attack-shark-battery.service

# 5. Udev rules (optional sudo)
echo "[4/4] Checking udev rules..."
if [ -d "/etc/udev/rules.d" ]; then
    if [ "$EUID" -eq 0 ]; then
        cp "$SCRIPT_DIR/99-attack-shark.rules" "/etc/udev/rules.d/99-attack-shark.rules"
        udevadm control --reload-rules && udevadm trigger
        echo "Udev rules installed."
    else
        echo "Tip: To allow unprivileged access without root, you can install udev rules:"
        echo "  sudo cp $SCRIPT_DIR/99-attack-shark.rules /etc/udev/rules.d/"
        echo "  sudo udevadm control --reload-rules && sudo udevadm trigger"
    fi
fi

echo ""
echo "=== Installation Complete! ==="
echo "The battery indicator is now active in your GNOME / desktop panel."
echo "Service status: systemctl --user status attack-shark-battery.service"
