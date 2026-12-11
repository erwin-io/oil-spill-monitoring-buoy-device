import unittest
from services.uplink import upload_one, PATH

class Queue:
    def __init__(self):
        self.record = ("sample.json", {"measurementId": "sample"})
        self.acked = []
    def peek(self):
        return self.record
    def acknowledge(self, path):
        self.acked.append(path)

class Transport:
    def __init__(self, status):
        self.status = status
    def request(self, method, path, headers, record):
        assert method == "POST" and path == PATH
        assert headers["X-Device-ID"] == "test"
        return {"status": self.status}

class UplinkTests(unittest.TestCase):
    def test_only_success_acknowledges(self):
        for status in (200, 201, 400, 401, 429, 503):
            queue = Queue()
            self.assertEqual(upload_one(queue, {"deviceId": "test", "deviceKey": "test"}, Transport(status)), status)
            self.assertEqual(bool(queue.acked), status in (200, 201))

    def test_empty_queue(self):
        queue = Queue()
        queue.record = None
        self.assertIsNone(upload_one(queue, {}, None))

    def test_network_status_reports_actual_interfaces(self):
        from services.uplink import network_status
        from unittest.mock import Mock
        wifi = Mock()
        wifi.name = "BlueGuard-test"
        wifi.ap.active.return_value = True
        wifi.ap.ifconfig.return_value = ("192.168.4.1",)
        wifi.sta.active.return_value = True
        wifi.sta.isconnected.return_value = False
        status = network_status(wifi, phase="WIFI_FALLBACK")
        self.assertEqual(status["ap"]["ip"], "192.168.4.1")
        self.assertTrue(status["ap"]["portalReady"])
        self.assertFalse(status["sta"]["connected"])
        self.assertIsNone(status["sta"]["ip"])
        wifi.ap.active.return_value = False
        wifi.sta.isconnected.return_value = True
        wifi.sta.ifconfig.return_value = ("192.168.1.20",)
        status = network_status(wifi, "WIFI", "LINK_UP")
        self.assertFalse(status["ap"]["active"])
        self.assertFalse(status["ap"]["portalReady"])
        self.assertEqual(status["sta"]["ip"], "192.168.1.20")
        self.assertNotIn("password", str(status))

    def test_network_status_unknown_without_interfaces(self):
        from services.uplink import network_status
        status = network_status(None, phase="WIFI_INIT_FAILED")
        self.assertIsNone(status["ap"]["active"])
        self.assertIsNone(status["sta"]["connected"])

    def test_fallback_keeps_portal_available_and_recovers_sta(self):
        from services.uplink import worker
        from unittest.mock import Mock, patch
        class Clock:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self, a, b): return a - b
            def sleep_ms(self, ms): self.now += ms
        clock = Clock()
        wifi = Mock()
        wifi.name = "BlueGuard-test"
        active = {"ap": False, "sta": False}
        state = {"connected": False, "attempts": 0, "submitted": False}
        def activate(name, value=None):
            if value is not None:
                active[name] = value
            return active[name]
        wifi.ap.active.side_effect = lambda value=None: activate("ap", value)
        wifi.sta.active.side_effect = lambda value=None: activate("sta", value)
        wifi.ap.ifconfig.return_value = ("192.168.4.1",)
        wifi.sta.ifconfig.return_value = ("192.168.1.20",)
        wifi.sta.isconnected.side_effect = lambda: state["connected"]
        wifi.sta.disconnect.side_effect = OSError(123)
        def open_ap():
            active["ap"] = True
            wifi.server = object()
        def close_ap():
            active["ap"] = False
            wifi.server = None
        wifi.open.side_effect = open_ap
        wifi.close.side_effect = close_ap
        def poll():
            if clock.now >= 125000 and not state["submitted"]:
                state["submitted"] = True
                return True
            return False
        wifi.poll.side_effect = poll
        def connect(*args):
            self.assertTrue(active["ap"])
            state["attempts"] += 1
            if state["attempts"] == 1:
                raise OSError(123)
            state["connected"] = True
        wifi.sta.connect.side_effect = connect
        snapshots = []
        with patch("services.uplink.WifiSetup", return_value=wifi), \
             patch("services.uplink.open_board_cellular", side_effect=OSError(5)) as lte, \
             patch("services.uplink.load_wifi", side_effect=lambda: ("test", "secret123") if state["submitted"] else None), \
             patch("builtins.print"):
            worker(clock, Queue(), {"apName": "test", "apPassword": "secret123", "apn": "internet",
                                   "uploadEnabled": False},
                   lambda: clock.now > 170000, snapshots.append)
        self.assertEqual(lte.call_count, 1)
        self.assertEqual(state["attempts"], 2)
        self.assertTrue(any(s["phase"] == "STA_RETRY" and s["ap"]["active"] for s in snapshots))
        self.assertTrue(any(s["route"] == "WIFI" and s["sta"]["connected"] and s["ap"]["active"]
                            for s in snapshots))
        self.assertTrue(all(s["ap"]["active"] and s["sta"]["active"]
                            for s in snapshots if s["phase"] not in ("STARTING", "STOPPED")))
        self.assertEqual(snapshots[-1]["phase"], "STOPPED")
