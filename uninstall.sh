#!/usr/bin/env bash
set -e

echo "=== Attack Shark Linux Indicator Uninstaller ==="

echo "Stopping and disabling systemd service..."
systemctl --user stop attack-shark-battery.service 2>/dev/null || true
systemctl --user disable attack-shark-battery.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/attack-shark-battery.service"
systemctl --user daemon-reload

echo "Removing installed files..."
rm -f "$HOME/.local/bin/attack_shark_tray.py"
rm -f "$HOME/.local/bin/attack_shark_battery.py"
rm -f "$HOME/.local/bin/icons.py"
rm -rf "$HOME/.local/share/attack-shark"

echo "Uninstall complete."
