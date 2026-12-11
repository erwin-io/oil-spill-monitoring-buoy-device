import unittest
from app.sampling import SamplingCycle, LIT_TIMES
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
        if self.fail:
            raise OSError("sensor fault")
        self.clock.sleep_ms(1800 if self.slow else 150)
        return {k: 30 if self.state["uv"] else 10 for k in CHANNELS}

class SamplingTests(unittest.TestCase):
    def setup_cycle(self, fail=False, slow=False):
        clock = Clock()
        state = {"pump": False, "uv": True}
        sensor = Sensor(state, clock, fail, slow)
        cycle = SamplingCycle(clock, lambda x: state.update(pump=x),
                              sensor)
        return cycle, clock, state

    def test_continuous_uv_spectra_while_pumping(self):
        cycle, clock, state = self.setup_cycle()
        record = cycle.run(include_raw=True)
        self.assertEqual(clock.now, 60000)
        self.assertEqual(cycle.sensor.reads,
                         [(t, True) for t in LIT_TIMES])
        self.assertEqual(record["uvOn"]["f1"], 30)
        self.assertEqual(record["sensor"], "AS7341")
        self.assertEqual(record["schemaVersion"], 7)
        self.assertEqual(record["opticalProfile"], {"gainCode": 9, "atime": 119, "astep": 599})
        self.assertEqual(len(record["uvOn"]), 8)
        self.assertEqual(record["repeatCount"], 5)
        self.assertNotIn("uvOff", record)
        self.assertNotIn("fluorescence", record)
        self.assertEqual(record["excitationMode"], "CONTINUOUS_UV")
        self.assertEqual(len(record["rawUvOn"]), 5)
        self.assertEqual(record["classification"], "INCONCLUSIVE")
        self.assertEqual(state, {"pump": False, "uv": True})

    def test_fault_disables_pump_only(self):
        cycle, _, state = self.setup_cycle(True)
        with self.assertRaises(OSError):
            cycle.run()
        self.assertEqual(state, {"pump": False, "uv": True})

    def test_slow_spectrum_rejects_cycle(self):
        cycle, _, state = self.setup_cycle(slow=True)
        with self.assertRaises(ValueError):
            cycle.run()
        self.assertEqual(state, {"pump": False, "uv": True})

    def test_progress_keeps_sampling_schedule_and_reports_stages(self):
        cycle, clock, state = self.setup_cycle()
        messages = []
        cycle.run(progress=messages.append)
        self.assertEqual(clock.now, 60000)
        self.assertEqual(cycle.sensor.reads, [(t, True) for t in LIT_TIMES])
        self.assertIn("Filling: 10/30 seconds", messages)
        self.assertIn("Filling: 20/30 seconds", messages)
        self.assertIn("AS7341: reading spectrum 5/5", messages)
        self.assertIn("AS7341: spectrum 5/5 acquired", messages)
        self.assertEqual(messages[-1], "Pump OFF; calculating median spectrum")
        self.assertFalse(state["pump"])

    def test_progress_identifies_sensor_fault_and_pump_stays_off(self):
        cycle, _, state = self.setup_cycle(fail=True)
        messages = []
        with self.assertRaises(OSError):
            cycle.run(progress=messages.append)
        self.assertEqual(messages[-1], "AS7341: reading spectrum 1/5")
        self.assertFalse(state["pump"])

    def test_cutout_during_sampling_aborts_and_turns_pump_off(self):
        cycle, clock, state = self.setup_cycle()
        class Pump:
            def __call__(self, enabled):
                state["pump"] = enabled
            def check(self):
                if clock.now >= 31000:
                    raise RuntimeError("cutout")
        cycle.pump = Pump()
        with self.assertRaises(RuntimeError):
            cycle.run()
        self.assertFalse(state["pump"])
        self.assertEqual(len(cycle.sensor.reads), 1)
