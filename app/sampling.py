"""Flow-through acquisition with continuous hardware-powered UV; pump fail OFF."""
from drivers.as7341 import CHANNELS
from config import SPECTRAL_REPEATS, MEASUREMENT_SCHEMA, optical_profile

FILL_MS = 30000
PUMP_MS = 60000
CYCLE_MS = 90000
LIT_TIMES = (30000, 36000, 42000, 48000, 54000)
REPEATS = SPECTRAL_REPEATS
MAX_SPECTRUM_MS = 1500

def median(values):
    values = sorted(values)
    n = len(values)
    return (values[(n-1)//2] + values[n//2]) / 2

def spectrum(sensor):
    result = sensor.read_spectrum()
    if set(result) != set(CHANNELS) or any(
        type(v) is not int or not 0 <= v < 65535 for v in result.values()
    ):
        raise ValueError("Invalid spectrum")
    return result

class SamplingCycle:
    def __init__(self, clock, pump, sensor):
        self.clock, self.pump, self.sensor = clock, pump, sensor

    def run(self, include_raw=False, progress=None):
        clock = self.clock
        start = clock.ticks_ms()
        def elapsed():
            return clock.ticks_diff(clock.ticks_ms(), start)
        def check_pump():
            check = getattr(self.pump, "check", None)
            if check is not None:
                check()
        def wait_until(target):
            while True:
                check_pump()
                remaining = target - elapsed()
                if remaining <= 0:
                    return
                clock.sleep_ms(min(50, remaining))
        def report(message):
            if progress is not None:
                progress(message)
        values = []
        try:
            report("Pump ON command; filling optical chamber (30s)")
            self.pump(True)
            if progress is not None:
                for target in (10000, 20000):
                    wait_until(target)
                    report("Filling: %d/30 seconds" % (target // 1000))
            for index, target in enumerate(LIT_TIMES):
                wait_until(target)
                report("AS7341: reading spectrum %d/%d" % (index + 1, REPEATS))
                before = elapsed()
                if before > 59000 - MAX_SPECTRUM_MS:
                    raise ValueError("Insufficient time for spectrum")
                values.append(spectrum(self.sensor))
                check_pump()
                if elapsed() - before > MAX_SPECTRUM_MS or elapsed() >= 59000:
                    raise ValueError("Spectrum outside acquisition window")
                report("AS7341: spectrum %d/%d acquired" % (index + 1, REPEATS))
            report("Sampling complete; finishing pump cycle")
            wait_until(PUMP_MS)
            check_pump()
        finally:
            self.pump(False)
        report("Pump OFF; calculating median spectrum")
        on = {k: median([s[k] for s in values]) for k in CHANNELS}
        record = {"schemaVersion": MEASUREMENT_SCHEMA, "opticalProfile": optical_profile(), "sensor": "AS7341", "excitationMode": "CONTINUOUS_UV",
                  "uvOn": on, "repeatCount": REPEATS, "classification": "INCONCLUSIVE",
                  "qualityFlags": ["FILL_NOT_VERIFIED", "UV_STATE_NOT_VERIFIED",
                                   "MODEL_NOT_VALIDATED"]}
        if include_raw:
            record["rawUvOn"] = values
        return record
