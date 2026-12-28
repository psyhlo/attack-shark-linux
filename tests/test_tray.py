#!/usr/bin/env python3
"""Unit tests for Attack Shark tray battery decoding, multi-device priority, and DPI handling."""

import sys
import types
import unittest
from unittest.mock import MagicMock, patch


def _install_gi_stubs():
    """Install minimal gi/hid stubs so tests run without a display server or hardware."""
    if 'hid' not in sys.modules:
        sys.modules['hid'] = MagicMock()

    gi_mod = types.ModuleType('gi')
    gi_mod.require_version = MagicMock()
    repo_mod = types.ModuleType('gi.repository')
    repo_mod.Gtk = MagicMock()
    repo_mod.AppIndicator3 = MagicMock()
    repo_mod.GLib = MagicMock()
    repo_mod.GLib.idle_add = MagicMock(side_effect=lambda fn, *a: fn(*a))
    repo_mod.Gio = MagicMock()
    gi_mod.repository = repo_mod

    sys.modules['gi'] = gi_mod
    sys.modules['gi.repository'] = repo_mod


_install_gi_stubs()
import src.attack_shark_tray as tray  # noqa: E402


class TestBatteryAndDpi(unittest.TestCase):
    def setUp(self):
        tray.GLib.idle_add.reset_mock()
        self.indicator = MagicMock()
        self.state = tray.BatteryState()

    @patch('src.attack_shark_tray.time.monotonic')
    @patch('src.attack_shark_tray.update_ui')
    @patch('src.attack_shark_tray.send_notification')
    def test_10_step_scaling_and_full_transition(self, mock_notify, mock_ui, mock_mono):
        mock_mono.return_value = 100.0
        # Discharging at 80% (raw_level = 8)
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x01, 0x08], 0xfa60, self.indicator, None, self.state)
        self.assertEqual(self.state.last_pct, 80)
        self.assertEqual(self.state.last_status, 1)
        mock_ui.assert_called_once()

        # Plugged in, Status 3 (Charging)
        mock_mono.return_value = 105.0
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x03, 0x0a], 0xfa61, self.indicator, None, self.state)
        self.assertEqual(self.state.last_pct, 100)
        self.assertEqual(self.state.last_status, 3)
        mock_notify.assert_called_with("Attack Shark X6", "Зареждане...", icon="battery-charging")

        # Initial Status 2 (Full) is debounced as Status 3 until sustained >= 30s
        mock_mono.return_value = 110.0
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x02, 0x0a], 0xfa61, self.indicator, None, self.state)
        self.assertEqual(self.state.last_status, 3)

        # Sustained Status 2 after 30s transitions to Full and notifies
        mock_mono.return_value = 141.0
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x02, 0x0a], 0xfa61, self.indicator, None, self.state)
        self.assertEqual(self.state.last_status, 2)
        mock_notify.assert_called_with("Attack Shark X6", "Напълно заредена (100%)", icon="battery-full-charged")

    @patch('src.attack_shark_tray.time.monotonic')
    @patch('src.attack_shark_tray.update_ui')
    def test_discharging_hysteresis_filters_oscillation(self, mock_ui, mock_mono):
        mock_mono.return_value = 100.0
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x01, 0x04], 0xfa60, self.indicator, None, self.state)
        self.assertEqual(self.state.last_pct, 40)

        # Brief drop to 30% then back to 40% within 12s stays at 40%
        mock_mono.return_value = 104.0
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x01, 0x03], 0xfa60, self.indicator, None, self.state)
        self.assertEqual(self.state.last_pct, 40)
        mock_mono.return_value = 108.0
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x01, 0x04], 0xfa60, self.indicator, None, self.state)
        self.assertEqual(self.state.last_pct, 40)

        # Sustained 30% for >= 12s updates to 30%
        mock_mono.return_value = 110.0
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x01, 0x03], 0xfa60, self.indicator, None, self.state)
        self.assertEqual(self.state.last_pct, 40)
        mock_mono.return_value = 123.0
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x01, 0x03], 0xfa60, self.indicator, None, self.state)
        self.assertEqual(self.state.last_pct, 30)

    @patch('src.attack_shark_tray.update_ui')
    def test_high_res_device_does_not_misscale_10_percent(self, mock_ui):
        # First packet > 10 marks device as 0..100 native
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x01, 0x37], 0xfa60, self.indicator, None, self.state)
        self.assertEqual(self.state.last_pct, 55)

        # Subsequent 10% should stay 10%, not become 100%
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x01, 0x0a], 0xfa60, self.indicator, None, self.state)
        self.assertEqual(self.state.last_pct, 10)

    @patch('src.attack_shark_tray.update_ui')
    def test_wired_device_takes_priority_over_dongle(self, mock_ui):
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x03, 0x0a], 0xfa61, self.indicator, None, self.state)
        mock_ui.reset_mock()

        # Secondary dongle packet within 10s should be ignored
        tray.process_hid_packet([0x03, 0x10, 0x40, 0x01, 0x05], 0xfa60, self.indicator, None, self.state)
        mock_ui.assert_not_called()
        self.assertEqual(self.state.last_pid, 0xfa61)

    @patch('src.attack_shark_tray.handle_dpi_change')
    def test_hardware_dpi_uses_ratbag_resolution_and_idle_returns_false(self, mock_dpi_ui):
        dpi_mgr = MagicMock()
        dpi_mgr.get_dpi_for_stage.return_value = 4200
        dpi_mgr.set_active_index.return_value = True

        tray.process_hid_packet([0x03, 0x10, 0x10, 0x03, 0x00], 0xfa60, self.indicator, dpi_mgr, self.state)

        dpi_mgr.get_dpi_for_stage.assert_called_once_with(3)
        mock_dpi_ui.assert_called_once_with(4200, 3, notify=True)
        dpi_mgr.set_active_index.assert_called_once_with(2, 0xfa60, True)


if __name__ == '__main__':
    unittest.main()
