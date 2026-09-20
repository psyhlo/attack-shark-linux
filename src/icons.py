#!/usr/bin/env python3
"""
Attack Shark SVG Icon Generator
Creates high-contrast, scalable SVG icons of the mouse with battery level color coding.
"""

import os

COLOR_FULL = "#2ec27e"         # >= 70% (Deep Emerald Green)
COLOR_GOOD = "#57e389"         # 50-69% (Light Mint Green)
COLOR_MEDIUM = "#f6d32d"       # 25-49% (Vibrant Yellow)
COLOR_LOW = "#ff7800"          # 15-24% (Warning Orange)
COLOR_CRITICAL = "#e01b24"     # < 15% (Urgent Red)
COLOR_CHARGING = "#3584e4"     # Charging (Electric Blue)
COLOR_CHARGING_FULL = "#2ec27e"# Charging Complete on Dock (Green with bolt)
COLOR_DISCONNECTED = "#77767b" # Disconnected / Asleep (Muted Gray)

def make_mouse_svg(fill_color: str, has_bolt: bool = False) -> str:
    """Generates a 24x24 SVG mouse icon with optional lightning bolt indicator."""
    bolt_svg = ""
    if has_bolt:
        bolt_svg = """
  <circle cx="17" cy="17" r="5.5" fill="#1e1e1e"/>
  <path fill="#f6d32d" d="M 17.5,12.5 L 14.5,17 L 17,17 L 16.5,21.5 L 19.5,16.5 L 17,16.5 Z"/>"""

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
  <path fill="{fill_color}" d="M 12,2 C 8.69,2 6,4.69 6,8 v 8 c 0,3.31 2.69,6 6,6 3.31,0 6,-2.69 6,-6 V 8 C 18,4.69 15.31,2 12,2 Z m 0,3.5 c 0.6,0 1,0.45 1,1 v 3 c 0,0.55 -0.4,1 -1,1 -0.6,0 -1,-0.45 -1,-1 v -3 c 0,-0.55 0.4,-1 1,-1 z"/>{bolt_svg}
</svg>"""

def get_icons_map() -> dict:
    return {
        "mouse_full": make_mouse_svg(COLOR_FULL),
        "mouse_good": make_mouse_svg(COLOR_GOOD),
        "mouse_medium": make_mouse_svg(COLOR_MEDIUM),
        "mouse_low": make_mouse_svg(COLOR_LOW),
        "mouse_critical": make_mouse_svg(COLOR_CRITICAL),
        "mouse_charging": make_mouse_svg(COLOR_CHARGING, has_bolt=True),
        "mouse_charging_full": make_mouse_svg(COLOR_CHARGING_FULL, has_bolt=True),
        "mouse_disconnected": make_mouse_svg(COLOR_DISCONNECTED),
    }

def ensure_icons(target_dir: str):
    """Ensures all icon files exist in target_dir and writes fresh SVGs."""
    os.makedirs(target_dir, exist_ok=True)
    for name, content in get_icons_map().items():
        file_path = os.path.join(target_dir, f"{name}.svg")
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content.strip() + "\n")

if __name__ == "__main__":
    import sys
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "../assets/icons"
    ensure_icons(out_dir)
    print(f"Icons generated in: {os.path.abspath(out_dir)}")
