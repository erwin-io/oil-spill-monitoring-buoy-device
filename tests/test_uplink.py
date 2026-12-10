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
