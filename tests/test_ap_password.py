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
            # Count input elements, not the JavaScript assignment that masks them.
            import re
            self.assertEqual(len(re.findall(r'<input[^>]*type="password"', html)), 4)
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
        wifi.control.snapshot.return_value = {"mode": "AUTO", "busy": False, "pending": False,
                                               "message": "Ready", "fault": False}
        wifi.server = Mock()
        wifi.apply_password = Mock()
        client = Mock()
        client.write.side_effect = lambda data: len(data)
        wifi.server.accept.return_value = (client, ("192.168.4.2", 1234))
        data = body.encode()
        client.recv.return_value = (("POST " + path + " HTTP/1.1\r\nAccept: application/json\r\nContent-Length: " +
                                     str(len(data)) + "\r\n\r\n").encode() + data)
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


    def test_async_results_and_errors_keep_truthful_status(self):
        wifi, client = self.request("/ap-password",
            "token=test-token&current=bad&new=12345678&repeat=12345678")
        with patch("services.wifi_setup.save_ap_password") as save:
            wifi.poll()
        save.assert_not_called()
        response = client.write.call_args.args[0]
        self.assertIn(b"400 Bad Request", response)
        self.assertIn(b"application/json", response)
        self.assertIn(b"Current AP password is incorrect", response)
        wifi, client = self.request("/control", "token=test-token&action=maintenance&confirm=YES")
        wifi.poll()
        self.assertIn(b"202 Accepted", client.write.call_args.args[0])
        wifi, client = self.request("/control", "token=test-token&action=flush&confirm=YES")
        wifi.control.request.side_effect = ValueError("Maintenance must be idle")
        wifi.poll()
        self.assertIn(b"400 Bad Request", client.write.call_args.args[0])
        self.assertIn(b"Maintenance must be idle", client.write.call_args.args[0])
        wifi, client = self.request("/ap-password",
            "token=test-token&current=12345678&new=private-1234&repeat=private-1234")
        with patch("services.wifi_setup.save_ap_password", side_effect=OSError(28)):
            wifi.poll()
        self.assertIn(b"500 Server Error", client.write.call_args.args[0])
        wifi.apply_password.assert_not_called()

    def test_password_change_acknowledged_before_reconnect(self):
        wifi, client = self.request("/ap-password",
            "token=test-token&current=12345678&new=private-1234&repeat=private-1234")
        def apply():
            self.assertIn(b"Reconnect to BlueGuard", client.write.call_args.args[0])
            client.close.assert_called_once()
        wifi.apply_password.side_effect = apply
        with patch("services.wifi_setup.save_ap_password") as save, patch("time.sleep"):
            wifi.poll()
        save.assert_called_once_with("private-1234")
        wifi.apply_password.assert_called_once()

    def test_native_form_fallback_redirects_to_get_dashboard_with_notice(self):
        wifi, client = self.request("/ap-password",
            "token=test-token&current=12345678&new=12345678&repeat=12345678")
        client.recv.return_value = client.recv.return_value.replace(b"Accept: application/json\r\n", b"")
        wifi.poll()
        response = client.write.call_args.args[0]
        self.assertIn(b"303 See Other", response)
        location = response.split(b"Location: ", 1)[1].split(b"\r\n", 1)[0]
        self.assertTrue(location.startswith(b"/?notice="))
        client.recv.return_value = b"GET " + location + b" HTTP/1.1\r\n\r\n"
        client.write.reset_mock()
        wifi.poll()
        response = b"".join(c.args[0] for c in client.write.call_args_list)
        self.assertIn(b"text/html", response)
        body = self.decode_chunked(response)
        self.assertIn(b"BlueGuard Buoy", body)
        self.assertIn(b"No reconnect needed", body)
        self.assertIn(b'id="notice"', body)
        self.assertIsNone(wifi.redirect_notice)

    def test_status_fragment_no_full_page_and_script_intercepts_all_forms(self):
        wifi, client = self.request("/control", "ignored")
        client.recv.return_value = b"GET /status HTTP/1.1\r\n\r\n"
        wifi.poll()
        response = client.write.call_args.args[0]
        self.assertIn(b'id="operations"', response)
        self.assertNotIn(b"<!doctype", response)
        html = page(wifi.control, "test-token").decode()
        self.assertIn('src="/portal.js"', html)
        script = Path("web/portal.js").read_text()
        self.assertIn('document.addEventListener("submit"', script)
        self.assertIn("e.preventDefault()", script)
        self.assertIn("new URLSearchParams(new FormData(form))", script)
        self.assertIn("setInterval(refresh,5000)", script)


    def test_health_and_streamed_dashboard(self):
        wifi, client = self.request("/", "ignored")
        client.recv.return_value = b"GET /health HTTP/1.1\r\n\r\n"
        wifi.poll()
        self.assertIn(b"BlueGuard AP HTTP OK", client.write.call_args.args[0])
        client.write.reset_mock()
        client.recv.return_value = b"GET /?fresh=1 HTTP/1.1\r\n\r\n"
        wifi.poll()
        chunks = [c.args[0] for c in client.write.call_args_list]
        self.assertGreater(len(chunks), 4)
        self.assertLessEqual(max(map(len, chunks)), 3072)
        raw = b"".join(chunks)
        self.assertIn(b"HTTP/1.1 200 OK", raw)
        self.assertIn(b"Transfer-Encoding: chunked", raw)
        self.assertTrue(raw.endswith(b"0\r\n\r\n"))
        body = self.decode_chunked(raw)
        self.assertIn(b"BlueGuard Buoy", body)
        self.assertIn(b'Save AP password', body)
        self.assertNotIn(b"303 See Other", raw)

    def test_invalid_get_does_not_redirect(self):
        wifi, client = self.request("/", "ignored")
        client.recv.return_value = b"GET /missing HTTP/1.1\r\n\r\n"
        wifi.poll()
        self.assertIn(b"404 Not Found", client.write.call_args.args[0])
        self.assertNotIn(b"Location:", client.write.call_args.args[0])

    def test_dashboard_write_failure_does_not_redirect(self):
        wifi, client = self.request("/", "ignored")
        client.recv.return_value = b"GET / HTTP/1.1\r\n\r\n"
        client.write.side_effect = OSError(12)
        with patch("builtins.print") as log:
            wifi.poll()
        client.write.assert_called_once()
        self.assertIn("SEND_DASHBOARD", str(log.call_args_list))
        client.close.assert_called_once()


    def decode_chunked(self, raw):
        body = raw.split(b"\r\n\r\n", 1)[1]
        out = b""
        while True:
            size, body = body.split(b"\r\n", 1)
            n = int(size, 16)
            if not n:
                self.assertEqual(body, b"\r\n")
                return out
            out += body[:n]
            self.assertEqual(body[n:n+2], b"\r\n")
            body = body[n+2:]

    def test_assets_stream_from_flash(self):
        for path, filename in (("/portal.js", "web/portal.js"), ("/portal.css", "web/portal.css")):
            wifi, client = self.request("/", "ignored")
            client.recv.return_value = ("GET " + path + " HTTP/1.1\r\n\r\n").encode()
            wifi.poll()
            writes = [c.args[0] for c in client.write.call_args_list]
            self.assertLessEqual(max(map(len, writes)), 512)
            header, body = b"".join(writes).split(b"\r\n\r\n", 1)
            self.assertIn(b"200 OK", header)
            self.assertEqual(body, Path(filename).read_bytes())
            self.assertFalse(wifi.http_busy)

    def test_none_write_is_not_success(self):
        wifi, client = self.request("/", "ignored")
        client.write.side_effect = None
        client.write.return_value = None
        with self.assertRaises(OSError):
            wifi.write_all(client, b"test")
