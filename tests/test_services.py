import unittest
from services.api_client import ApiClient
from services.telemetry import TelemetryService
from services.health import HealthService
from tests.fakes.device import FakeClock, FakeIds, FakeMeasurementSource, FakeHealthSource, FakeTransport


class ServicesTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.ids = FakeIds()
        self.transport = FakeTransport()

    def test_capture_measurement_without_sensor(self):
        record = TelemetryService(FakeMeasurementSource(), self.clock, self.ids).capture()
        self.assertEqual(record["classification"], "NORMAL")
        self.assertEqual(record["qualityFlags"], ["SIMULATED_DO_NOT_USE_FOR_SCIENCE"])
        self.assertEqual(set(record["spectral"]), {"f415", "f445", "f480", "f515", "f555", "f590"})

    def test_fake_api_measurement_transport(self):
        record = TelemetryService(FakeMeasurementSource(), self.clock, self.ids).capture()
        response = ApiClient("buoy_SIM", "FAKE_TEST_CREDENTIAL_ONLY", self.transport).post_measurement(record)
        self.assertTrue(response["simulated"])
        self.assertEqual(self.transport.calls[0]["path"], "/api/v1/device/measurements")
        self.assertEqual(self.transport.calls[0]["headers"]["X-Device-ID"], "buoy_SIM")

    def test_health_without_hardware(self):
        report = HealthService(FakeHealthSource(), self.clock, self.ids).capture()
        self.assertEqual(report["batteryPercent"], 83)
        self.assertNotIn("uptime", report)
        self.assertEqual(ApiClient("buoy_SIM", "FAKE_TEST_CREDENTIAL_ONLY", self.transport).post_health(report)["status"], 201)
        self.assertEqual(self.transport.calls[0]["path"], "/api/v1/device/health")



if __name__ == "__main__":
    unittest.main()
