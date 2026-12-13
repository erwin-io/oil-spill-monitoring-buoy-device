import unittest
import tempfile
from pathlib import Path
from app.terminal import menu, baseline, calibration, diagnostic, prediction, flush, clean_water_calibration
from app.dataset_recorder import metadata, record_samples, append_record
from app.sampling import SamplingCycle
from drivers.as7341 import CHANNELS

from tests.test_sampling_poc import Clock

class Sensor:
    def __init__(self, state):
        self.state = state
    def read_spectrum(self):
        return {k: 20 if self.state["uv"] else 5 for k in CHANNELS}

class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.state = {"pump": False, "uv": True}
        self.pump = lambda v: self.state.update(pump=v)
        self.cycle = SamplingCycle(Clock(), self.pump, Sensor(self.state))
    def reader(self, *answers):
        it = iter(answers)
        return lambda _: next(it)
    def test_dataset_preserves_raw_and_group(self):
        rows = []
        record_samples(self.cycle, metadata("batch1", "NORMAL", "seawater"), 2,
                       rows.append, lambda _: None)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["sampleGroup"], "batch1")
        self.assertEqual(rows[1]["sampleNumber"], 2)
        self.assertEqual(len(rows[0]["rawUvOn"]), 5)
        self.assertEqual(rows[0]["uvOn"]["f1"], 20)
        self.assertEqual(self.state, {"pump": False, "uv": True})
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "data.jsonl")
            append_record(rows[0], path, d)
            append_record(rows[1], path, d)
            self.assertEqual(len(Path(path).read_text().splitlines()), 2)
    def test_baseline_separate_record(self):
        rows = []
        baseline(self.cycle, self.reader("CLEAN_SEAWATER", "ref1", "YES"),
                 lambda _: None, rows.append)
        self.assertEqual(rows[0]["referenceId"], "ref1")
        self.assertNotIn("label", rows[0])
    def test_invalid_label_and_count(self):
        with self.assertRaises(ValueError):
            metadata("a", "UNKNOWN", "water")
        with self.assertRaises(ValueError):
            record_samples(self.cycle, metadata("a", "NORMAL", "water"), 31)
    def test_calibration_requires_confirmation(self):
        rows = []
        calibration(self.cycle, self.reader("a", "NORMAL", "water", "", "", "1", "NO"),
                    lambda _: None, rows.append)
        self.assertEqual(rows, [])
    def test_diagnostic_requires_confirmation(self):
        diagnostic(self.cycle, self.reader("PUMP", "NO"), lambda _: None)
        self.assertFalse(self.state["pump"])
        self.assertTrue(self.state["uv"])
    def test_stop_and_quit(self):
        called = []
        self.pump(True)
        menu(lambda: self.cycle, self.pump, lambda: called.append(True),
             self.reader("S", "Q"), lambda _: None)
        self.assertEqual(called, [])
        self.assertEqual(self.state, {"pump": False, "uv": True})
    def test_ctrl_c_returns_to_menu(self):
        def stop():
            self.pump(True)
            raise KeyboardInterrupt()
        menu(lambda: self.cycle, self.pump, stop,
             self.reader("A", "YES", "Q"), lambda _: None)
        self.assertEqual(self.state, {"pump": False, "uv": True})
    def test_unapproved_prediction_never_classifies(self):
        class Model:
            accepted = False
            def assess(self, record):
                return "PETROLEUM_OIL", 0.99, None
        out = []
        prediction(self.cycle, self.reader("YES"), out.append, Model)
        self.assertIn("Experimental oil signal: Oil-like signal", out[0])
        self.assertIn("EXPERIMENTAL MODEL PREDICTION (NOT VALIDATED)", out[0])
        self.assertNotIn("Validated classification:", out[0])

    def test_flush_runs_for_60_seconds_and_stops(self):
        from unittest.mock import Mock
        clock = Mock()
        out = []
        clock.sleep_ms.side_effect = lambda ms: self.assertTrue(self.state["pump"])
        flush(self.pump, clock, self.reader("YES"), out.append)
        self.assertEqual(clock.sleep_ms.call_count, 60)
        self.assertTrue(all(call.args == (1000,) for call in clock.sleep_ms.call_args_list))
        self.assertFalse(self.state["pump"])
        self.assertIn("Flushing: 60 / 60 seconds", out)

    def test_flush_cancel_and_interrupt(self):
        from unittest.mock import Mock
        clock = Mock()
        flush(self.pump, clock, self.reader("NO"), lambda _: None)
        clock.sleep_ms.assert_not_called()
        self.assertFalse(self.state["pump"])
        clock.sleep_ms.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            flush(self.pump, clock, self.reader("YES"), lambda _: None)
        self.assertFalse(self.state["pump"])

    def test_flush_menu_does_not_initialize_sensor(self):
        from unittest.mock import Mock, patch
        factory = Mock(side_effect=AssertionError("must not initialize sensor"))
        with patch("app.terminal.SystemClock", return_value=Mock()):
            menu(factory, self.pump, lambda: None,
                 self.reader("F", "YES", "Q"), lambda _: None)
        factory.assert_not_called()
        self.assertFalse(self.state["pump"])

    def test_clean_water_calibration_records_normal_with_raw_repeats(self):
        rows, out = [], []
        clean_water_calibration(self.cycle, self.reader("WATER-002", "DISTILLED", "", "YES"),
                                out.append, rows.append)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row["label"] == "NORMAL" and row["waterType"] == "DISTILLED"
                            and row["sampleGroup"] == "WATER-002" and len(row["rawUvOn"]) == 5
                            for row in rows))
        self.assertEqual([row["sampleNumber"] for row in rows], [1, 2, 3])
        self.assertTrue(any("NORMAL training sample: F1: 20" in line for line in out))
        self.assertFalse(self.state["pump"])

    def test_clean_water_calibration_rejects_unconfirmed_water(self):
        rows = []
        clean_water_calibration(self.cycle, self.reader("WATER-002", "TAP", "3", "NO"),
                                lambda _: None, rows.append)
        self.assertEqual(rows, [])
        self.assertFalse(self.state["pump"])
        with self.assertRaises(ValueError):
            clean_water_calibration(self.cycle, self.reader("WATER-002", "UNKNOWN"),
                                    lambda _: None, rows.append)

    def test_clean_water_menu_routes_to_calibration(self):
        from unittest.mock import patch
        with patch("app.terminal.clean_water_calibration") as collect:
            menu(lambda: self.cycle, self.pump, lambda: None, self.reader("W", "Q"),
                 lambda _: None)
            collect.assert_called_once()
        self.assertFalse(self.state["pump"])


    def test_motor_empty_requires_explicit_safe_setup_and_confirmation(self):
        from app.terminal import empty_motor_calibration
        from unittest.mock import patch
        with patch("app.mode_control.empty_motor_records") as collect:
            empty_motor_calibration(self.cycle,self.reader("UNKNOWN"),lambda _:None)
            empty_motor_calibration(self.cycle,self.reader("BYPASS","motor","DRY","3","NO"),lambda _:None)
            collect.assert_not_called()
            empty_motor_calibration(self.cycle,self.reader("BYPASS","motor","DRY","3","YES"),lambda _:None)
            collect.assert_called_once()
            self.assertEqual(collect.call_args.args[:5],(self.cycle,"motor","DRY",3,"BYPASS"))
        self.assertFalse(self.state["pump"])

    def test_motor_empty_menu_routes_to_calibration(self):
        from unittest.mock import patch
        with patch("app.terminal.empty_motor_calibration") as collect:
            menu(lambda:self.cycle,self.pump,lambda:None,self.reader("D","Q"),lambda _:None)
            collect.assert_called_once()
        self.assertFalse(self.state["pump"])
