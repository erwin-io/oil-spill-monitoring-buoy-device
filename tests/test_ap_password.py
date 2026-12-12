import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from services.wifi_setup import (DEFAULT_AP_PASSWORD, load_ap_password, save_ap_password,
                                 validate_ap_change, page, WifiSetup)


class APPasswordTests(unittest.TestCase):
    def test_default_legacy_and_persistent_override(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "ap.json")
            self.assertEqual(load_ap_password(DEFAULT_AP_PASSWORD, path), "12345678")
            self.assertEqual(load_ap_password("legacy-secret", path), "legacy-secret")
            save_ap_password("new-secret-123", path)
            self.assertEqual(load_ap_password("legacy-secret", path), "new-secret-123")
            with self.assertRaises(ValueError):
                save_ap_password("short", path)
            self.assertEqual(load_ap_password("legacy-secret", path), "new-secret-123")
            save_ap_password(DEFAULT_AP_PASSWORD, path)
            self.assertEqual(load_ap_password("legacy-secret", path), DEFAULT_AP_PASSWORD)

    def test_current_and_confirmation_required(self):
        fields = {"current": "12345678", "new": "private-1234", "repeat": "private-1234"}
        self.assertEqual(validate_ap_change(fields, DEFAULT_AP_PASSWORD), "private-1234")
        for changes in ({"current": "wrong"}, {"repeat": "wrong"}, {"new": "short", "repeat": "short"},
                        {"new": DEFAULT_AP_PASSWORD, "repeat": DEFAULT_AP_PASSWORD},
                        {"new": "bad\npassword", "repeat": "bad\npassword"}):
            with self.assertRaises(ValueError):
                validate_ap_change(dict(fields, **changes), DEFAULT_AP_PASSWORD)

    def test_default_page_limits_controls(self):
        control = Mock()
        html = page(control, "token", True).decode()
        self.assertIn("/ap-password", html)
        self.assertNotIn("Wi-Fi (STA)", html)
        self.assertNotIn("/control", html)
        control.snapshot.assert_not_called()
        html = page(None, "token").decode()
        self.assertIn("/ap-password", html)
        self.assertIn("Wi-Fi (STA)", html)

    def test_apply_rotates_token_and_restarts_ap(self):
        wifi = WifiSetup.__new__(WifiSetup)
        wifi.password, wifi.pending_password = "old-secret", "new-secret-123"
        wifi.token = "old-token"
        wifi.close, wifi.open = Mock(), Mock()
        wifi.apply_password()
        self.assertEqual(wifi.password, "new-secret-123")
        self.assertIsNone(wifi.pending_password)
        self.assertNotEqual(wifi.token, "old-token")
        wifi.close.assert_called_once()
        wifi.open.assert_called_once()
