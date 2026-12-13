import unittest
from unittest.mock import patch
from app.mode_control import ModeControl, current_mode, serial_selected, validate_job, empty_records
from app.runtime import CancellableClock, OperationCancelled
from tests.test_terminal import Sensor
from tests.test_sampling_poc import Clock
from app.sampling import SamplingCycle

class ModeTests(unittest.TestCase):
    def test_default_and_legacy(self):
        self.assertEqual(current_mode({}), "AUTO")
        self.assertEqual(current_mode({"bootMode": "calibration"}), "MAINTENANCE")
        self.assertTrue(serial_selected({"bootMode": "calibration"}))

    def test_auto_pauses_before_jobs_allowed(self):
        c = ModeControl({})
        with self.assertRaises(ValueError):
            c.request({"action": "flush", "confirm": "YES"})
        c.request({"action": "maintenance", "confirm": "YES"})
        self.assertTrue(c.stopped())
        self.assertEqual(c.begin_pending()[0], "maintenance")
        with patch("app.mode_control.persist_mode"):
            c.change_mode("MAINTENANCE")
        c.finish("done")
        c.request({"action": "flush", "confirm": "YES"})
        with self.assertRaises(ValueError):
            c.request({"action": "auto", "confirm": "YES"})
        self.assertEqual(c.begin_pending()[0], "flush")
        c.request({"action": "stop", "confirm": "YES"})
        self.assertTrue(c.stopped())

    def test_confirmation_and_label(self):
        with self.assertRaises(ValueError):
            validate_job({"action": "flush"})
        job = validate_job({"action": "oil", "confirm": "YES", "group": "oil1",
                            "water": "DISTILLED", "oil": "ENGINE_OIL"})
        self.assertEqual(job[1]["meta"]["label"], "PETROLEUM_OIL")

    def test_empty_never_energizes_pump(self):
        state = {"pump": False, "uv": True}
        calls, rows = [], []
        cycle = SamplingCycle(Clock(), calls.append, Sensor(state))
        empty_records(cycle, "empty1", "DRY", 2, lambda _: None, rows.append)
        self.assertEqual(calls, [False, False])
        self.assertEqual([r["label"] for r in rows], ["EMPTY", "EMPTY"])
        self.assertEqual(len(rows[0]["rawUvOn"]), 5)

    def test_cooperative_cancel(self):
        clock = Clock()
        c = CancellableClock(clock, lambda: clock.now >= 200)
        with self.assertRaises(OperationCancelled):
            c.sleep_ms(30000)
        self.assertEqual(clock.now, 200)

    def test_stop_cannot_race_active_auto_transition(self):
        c = ModeControl({"bootMode": "maintenance"})
        c.request({"action": "auto", "confirm": "YES"})
        self.assertEqual(c.begin_pending()[0], "auto")
        with self.assertRaises(ValueError):
            c.request({"action": "stop", "confirm": "YES"})
        self.assertFalse(c.stopped())

    def test_page_escapes_progress_and_hides_hardware_actions_in_auto(self):
        from services.wifi_setup import page
        c = ModeControl({})
        c.message = "<script>alert(1)</script>"
        html = page(c, "test-token").decode()
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn('value="maintenance"', html)
        self.assertNotIn('value="flush"', html)
        self.assertIn('value="test-token"', html)
        c.mode = "MAINTENANCE"
        html = page(c, "test-token").decode()
        self.assertIn('value="empty"', html)
        self.assertIn('value="flush"', html)
        c.busy = True
        self.assertNotIn('value="flush"', page(c, "test-token").decode())

    def test_latest_oil_check_remains_visible_during_progress(self):
        from services.wifi_setup import page
        c = ModeControl({})
        c.record_oil_check("Oil check: retest needed", "2026-12-12T10:41:20Z")
        c.report("Filling: 10/30 seconds")
        html = page(c, "test-token").decode()
        self.assertIn("Oil check: retest needed", html)
        self.assertIn("2026-12-12T10:41:20Z", html)
        self.assertIn("Filling: 10/30 seconds", html)


    def test_motor_active_empty_uses_production_timing_and_separate_label(self):
        from app.mode_control import empty_motor_records
        from drivers.as7341 import CHANNELS
        clock = Clock()
        state = {"pump": False}
        changes, reads, rows = [], [], []
        def pump(value):
            state["pump"] = value
            changes.append((clock.ticks_ms(), value))
        class MotorSensor:
            def read_spectrum(self):
                self_outer.assertTrue(state["pump"])
                reads.append(clock.ticks_ms())
                return dict((key, 20) for key in CHANNELS)
        self_outer = self
        empty_motor_records(SamplingCycle(clock, pump, MotorSensor()),
                            "EMPTY-MOTOR-001", "DRY", 2, "BYPASS", lambda _: None, rows.append)
        self.assertEqual(reads, [30000,36000,42000,48000,54000,120000,126000,132000,138000,144000])
        self.assertEqual([t for t,v in changes if v], [0,90000])
        self.assertIn((60000,False), changes)
        self.assertIn((150000,False), changes)
        self.assertFalse(state["pump"])
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r["label"]=="EMPTY" and r["waterType"]=="AIR" and
                            r["pumpMode"]=="ON" and r["pumpSetup"]=="BYPASS" and
                            len(r["rawUvOn"])==5 for r in rows))

    def test_motor_active_empty_failure_stops_pump_and_does_not_save(self):
        from app.mode_control import empty_motor_records
        clock=Clock()
        calls, rows=[], []
        class FailedSensor:
            def read_spectrum(self):
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            empty_motor_records(SamplingCycle(clock,calls.append,FailedSensor()),
                                "motor", "DRY", 1, "BYPASS", lambda _:None, rows.append)
        self.assertIn(True,calls)
        self.assertFalse(calls[-1])
        self.assertEqual(rows,[])
