import unittest
from app.sampling import SamplingCycle, DARK_TIMES, LIT_TIMES
from drivers.as7341 import CHANNELS

class Clock:
    def __init__(self):
        self.now = 0
    def sleep_ms(self, ms):
        self.now += ms
    def ticks_ms(self):
        return self.now
    def ticks_diff(self, a, b):
        return a - b

class Sensor:
    def __init__(self, state, clock, fail=False, slow=False):
        self.state, self.clock, self.fail, self.slow = state, clock, fail, slow
        self.reads = []
    def read_spectrum(self):
        assert self.state["pump"]
        self.reads.append((self.clock.now, self.state["uv"]))
        if self.fail and self.state["uv"]:
            raise OSError("sensor fault")
        self.clock.sleep_ms(1800 if self.slow else 150)
        return {k: 30 if self.state["uv"] else 10 for k in CHANNELS}

class SamplingTests(unittest.TestCase):
    def setup_cycle(self, fail=False, slow=False):
        clock = Clock()
        state = {"pump": False, "uv": False}
        sensor = Sensor(state, clock, fail, slow)
        cycle = SamplingCycle(clock, lambda x: state.update(pump=x),
                              sensor, lambda x: state.update(uv=x))
        return cycle, clock, state

    def test_paired_spectra_while_pumping(self):
        cycle, clock, state = self.setup_cycle()
        record = cycle.run(include_raw=True)
        self.assertEqual(clock.now, 60000)
        self.assertEqual(cycle.sensor.reads,
                         [(t, False) for t in DARK_TIMES] + [(t, True) for t in LIT_TIMES])
        self.assertEqual(record["fluorescence"]["f1"], 20)
        self.assertEqual(record["sensor"], "AS7341")
        self.assertEqual(record["schemaVersion"], 5)
        self.assertEqual(len(record["fluorescence"]), 8)
        self.assertEqual(record["repeatCount"], 5)
        self.assertEqual(len(record["rawUvOn"]), 5)
        self.assertEqual(record["classification"], "INCONCLUSIVE")
        self.assertEqual(state, {"pump": False, "uv": False})

    def test_fault_disables_both_outputs(self):
        cycle, _, state = self.setup_cycle(True)
        with self.assertRaises(OSError):
            cycle.run()
        self.assertEqual(state, {"pump": False, "uv": False})

    def test_slow_spectrum_rejects_cycle(self):
        cycle, _, state = self.setup_cycle(slow=True)
        with self.assertRaises(ValueError):
            cycle.run()
        self.assertEqual(state, {"pump": False, "uv": False})
