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
                        {"new": "bad\npassword", "repeat": "bad\npassword"}):
            with self.assertRaises(ValueError):
                validate_ap_change(dict(fields, **changes), DEFAULT_AP_PASSWORD)

    def test_same_and_default_password_allowed(self):
        self.assertEqual(validate_ap_change({"current": DEFAULT_AP_PASSWORD,
                                            "new": DEFAULT_AP_PASSWORD, "repeat": DEFAULT_AP_PASSWORD},
                                           DEFAULT_AP_PASSWORD), DEFAULT_AP_PASSWORD)
        self.assertEqual(validate_ap_change({"current": "old-secret",
                                            "new": DEFAULT_AP_PASSWORD, "repeat": DEFAULT_AP_PASSWORD},
                                           "old-secret"), DEFAULT_AP_PASSWORD)

    def test_default_page_shows_full_configuration_and_password_toggles(self):
        control = Mock()
        control.snapshot.return_value = {"mode": "AUTO", "busy": False, "pending": False,
                                         "message": "Ready", "fault": False}
        for default in (True, False):
            html = page(control, "token", default).decode()
            self.assertIn("/ap-password", html)
            self.assertIn("Wi-Fi (STA)", html)
            self.assertIn("/control", html)
            self.assertIn("Mode: AUTO", html)
            self.assertLess(html.index("Mode: AUTO"), html.index('id="ap"'))
            self.assertEqual(html.count('type="password"'), 4)
            self.assertEqual(html.count('onclick="togglePassword(this)"'), 4)
            for name in ("password", "current", "new", "repeat"):
                self.assertIn('aria-controls="' + name + '"', html)
                self.assertIn('id="' + name + '"', html)
        html = page(None, "token", True).decode()
        self.assertIn("/ap-password", html)
        self.assertIn("Wi-Fi (STA)", html)
        self.assertIn("Serial maintenance session", html)

    def request(self, path, body, password=DEFAULT_AP_PASSWORD):
        wifi = WifiSetup.__new__(WifiSetup)
        wifi.password, wifi.pending_password = password, None
        wifi.token = "test-token"
        wifi.control = Mock()
        wifi.server = Mock()
        wifi.apply_password = Mock()
        client = Mock()
        wifi.server.accept.return_value = (client, ("192.168.4.2", 1234))
        data = body.encode()
        client.recv.return_value = (("POST " + path + " HTTP/1.1\\r\\nContent-Length: " +
                                     str(len(data)) + "\\r\\n\\r\\n").encode() + data)
        return wifi, client

    def test_same_password_no_write_or_restart(self):
        wifi, client = self.request("/ap-password",
            "token=test-token&current=12345678&new=12345678&repeat=12345678")
        with patch("services.wifi_setup.save_ap_password") as save:
            self.assertFalse(wifi.poll())
        save.assert_not_called()
        wifi.apply_password.assert_not_called()
        self.assertIn(b"No reconnect needed", client.write.call_args.args[0])

    def test_default_password_allows_maintenance_post(self):
        wifi, client = self.request("/control", "token=test-token&action=maintenance&confirm=YES")
        self.assertFalse(wifi.poll())
        wifi.control.request.assert_called_once_with(
            {"token": "test-token", "action": "maintenance", "confirm": "YES"})

    def test_default_password_allows_sta_post(self):
        wifi, client = self.request("/", "token=test-token&ssid=TestWifi&password=12345678")
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "wifi.json")
            with patch("services.wifi_setup.PATH", path):
                self.assertTrue(wifi.poll())
            self.assertIn("TestWifi", Path(path).read_text())

    def test_invalid_token_still_blocks_requests(self):
        wifi, client = self.request("/control", "token=wrong&action=maintenance&confirm=YES")
        self.assertFalse(wifi.poll())
        wifi.control.request.assert_not_called()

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
