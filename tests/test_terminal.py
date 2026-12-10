import unittest
import tempfile
from pathlib import Path
from app.terminal import menu, baseline, calibration, diagnostic, prediction
from app.dataset_recorder import metadata, record_samples, append_record
from app.sampling import SamplingCycle
from drivers.as7341 import CHANNELS

class Clock:
    def sleep_ms(self, ms):
        pass

class Sensor:
    def __init__(self, state):
        self.state = state
    def read_spectrum(self):
        assert not self.state["pump"]
        return {k: 20 if self.state["uv"] else 5 for k in CHANNELS}

class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.state = {"pump": False, "uv": False}
        self.pump = lambda v: self.state.update(pump=v)
        self.uv = lambda v: self.state.update(uv=v)
        self.cycle = SamplingCycle(Clock(), self.pump, Sensor(self.state), self.uv)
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
        self.assertEqual(rows[0]["fluorescence"]["f1"], 15)
        self.assertEqual(self.state, {"pump": False, "uv": False})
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
        diagnostic(self.cycle, self.reader("UV", "NO"), lambda _: None)
        self.assertFalse(self.state["uv"])
    def test_stop_and_quit(self):
        called = []
        self.pump(True)
        menu(lambda: self.cycle, self.pump, self.uv, lambda: called.append(True),
             self.reader("S", "Q"), lambda _: None)
        self.assertEqual(called, [])
        self.assertEqual(self.state, {"pump": False, "uv": False})
    def test_ctrl_c_returns_to_menu(self):
        def stop():
            self.uv(True)
            raise KeyboardInterrupt()
        menu(lambda: self.cycle, self.pump, self.uv, stop,
             self.reader("A", "YES", "Q"), lambda _: None)
        self.assertEqual(self.state, {"pump": False, "uv": False})
    def test_unapproved_prediction_never_classifies(self):
        class Model:
            accepted = False
            def predict(self, record):
                return "PETROLEUM_OIL", 0.99
        out = []
        prediction(self.cycle, self.reader("YES"), out.append, Model)
        self.assertIn('"classification": "INCONCLUSIVE"', out[0])
