import unittest
from app.sampling import SamplingCycle
from drivers.as7343 import CHANNELS

class Clock:
    now = 0
    def ticks_ms(self):
        return self.now
    def ticks_diff(self, a, b):
        return a-b
    def sleep_ms(self, ms):
        self.now += ms

class Sensor:
    def __init__(self, clock, state, fail=False):
        self.clock, self.state, self.fail = clock, state, fail
        self.times = []
    def read_spectrum(self):
        self.times.append(self.clock.now)
        assert self.state["pump"]
        if self.fail:
            raise OSError("sensor fault")
        return {k: 20 for k in CHANNELS}

class SamplingTests(unittest.TestCase):
    def setup_cycle(self, fail=False):
        clock = Clock()
        state = {"pump": False}
        sensor = Sensor(clock, state, fail)
        cycle = SamplingCycle(clock, lambda x: state.update(pump=x),
                              sensor)
        return cycle, clock, state, sensor

    def test_window_and_raw_data(self):
        cycle, clock, state, sensor = self.setup_cycle()
        record = cycle.run()
        self.assertEqual(clock.now, 60000)
        self.assertTrue(all(30000 <= t < 60000 for t in sensor.times))
        self.assertEqual(record["repeatCount"], 6)
        self.assertEqual(record["uvOn"]["f1"], 20)
        self.assertEqual(record["excitationMode"], "CONTINUOUS_UV")
        self.assertNotIn("uvOff", record)
        self.assertNotIn("fluorescence", record)
        self.assertEqual(sensor.times, [30000, 35000, 40000, 45000, 50000, 55000])
        self.assertEqual(record["classification"], "INCONCLUSIVE")
        self.assertEqual(state, {"pump": False})

    def test_fault_disables_outputs(self):
        cycle, clock, state, sensor = self.setup_cycle(True)
        with self.assertRaises(OSError):
            cycle.run()
        self.assertEqual(state, {"pump": False})
