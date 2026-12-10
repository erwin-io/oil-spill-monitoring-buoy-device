"""Flow-through paired dark/UV acquisition; both relays fail OFF on exit."""
from drivers.as7341 import CHANNELS

FILL_MS = 30000
PUMP_MS = 60000
CYCLE_MS = 90000
DARK_TIMES = (30000, 31300, 32600, 33900, 35200)
LIT_TIMES = (39000, 43000, 47000, 51000, 55000)
REPEATS = len(DARK_TIMES)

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
    def __init__(self, clock, pump, sensor, uv):
        self.clock, self.pump, self.sensor, self.uv = clock, pump, sensor, uv

    def run(self, include_raw=False):
        clock = self.clock
        start = clock.ticks_ms()
        def elapsed():
            return clock.ticks_diff(clock.ticks_ms(), start)
        def wait_until(target):
            while elapsed() < target:
                clock.sleep_ms(min(50, target - elapsed()))
        def read_at(times, deadline):
            values = []
            for target in times:
                wait_until(target)
                if elapsed() > deadline - 1500:
                    raise ValueError("Insufficient time for spectrum")
                values.append(spectrum(self.sensor))
                if elapsed() >= deadline:
                    raise ValueError("Spectrum outside acquisition window")
            return values
        try:
            self.uv(False)
            self.pump(True)
            dark = read_at(DARK_TIMES, 37000)
            wait_until(37000)
            if elapsed() > 37500:
                raise ValueError("Late UV activation")
            self.uv(True)
            # At least two seconds of LED settling even if scheduling was late.
            clock.sleep_ms(2000)
            lit = read_at(LIT_TIMES, 59000)
            wait_until(59000)
            self.uv(False)
            wait_until(PUMP_MS)
        finally:
            try:
                self.uv(False)
            finally:
                self.pump(False)
        off = {k: median([s[k] for s in dark]) for k in CHANNELS}
        on = {k: median([s[k] for s in lit]) for k in CHANNELS}
        record = {"schemaVersion": 5, "sensor": "AS7341", "excitationMode": "PAIRED_UV",
                  "uvOn": on, "uvOff": off,
                  "fluorescence": {k: on[k] - off[k] for k in CHANNELS},
                  "repeatCount": REPEATS, "classification": "INCONCLUSIVE",
                  "qualityFlags": ["FILL_NOT_VERIFIED", "UV_STATE_NOT_VERIFIED",
                                   "MODEL_NOT_VALIDATED"]}
        if include_raw:
            record["rawUvOff"], record["rawUvOn"] = dark, lit
        return record
