import unittest
from app.sampling import SamplingCycle
from drivers.as7341 import CHANNELS

class Clock:
    now = 0
    def sleep_ms(self, ms):
        self.now += ms

class Sensor:
    def __init__(self, state, fail=False):
        self.state, self.fail = state, fail
    def read_spectrum(self):
        assert not self.state["pump"]
        if self.fail and self.state["uv"]:
            raise OSError("sensor fault")
        return {k: 30 if self.state["uv"] else 10 for k in CHANNELS}

class SamplingTests(unittest.TestCase):
    def setup_cycle(self, fail=False):
        clock = Clock()
        state = {"pump": False, "uv": False}
        return SamplingCycle(clock, lambda x: state.update(pump=x),
            Sensor(state, fail), lambda x: state.update(uv=x)), clock, state

    def test_paired_spectra(self):
        cycle, clock, state = self.setup_cycle()
        record = cycle.run()
        self.assertEqual(clock.now, 33000)
        self.assertEqual(record["uvOn"]["f1"], 30)
        self.assertEqual(record["uvOff"]["f1"], 10)
        self.assertEqual(record["fluorescence"]["f1"], 20)
        self.assertEqual(record["repeatCount"], 5)
        self.assertEqual(record["classification"], "INCONCLUSIVE")
        self.assertEqual(state, {"pump": False, "uv": False})

    def test_fault_disables_both_outputs(self):
        cycle, _, state = self.setup_cycle(True)
        with self.assertRaises(OSError):
            cycle.run()
        self.assertEqual(state, {"pump": False, "uv": False})
