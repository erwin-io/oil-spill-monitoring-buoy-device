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
