"""Paired dark and UV spectra after pumping; fail OFF on every exit."""
from drivers.as7341 import CHANNELS
from config import SPECTRAL_REPEATS

FILL_MS = 30000
SETTLE_MS = 2000
UV_SETTLE_MS = 1000
REPEATS = SPECTRAL_REPEATS
CYCLE_MS = 90000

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
        try:
            self.uv(False)
            self.pump(True)
            self.clock.sleep_ms(FILL_MS)
            self.pump(False)
            self.clock.sleep_ms(SETTLE_MS)
            dark = [spectrum(self.sensor) for _ in range(REPEATS)]
            self.uv(True)
            self.clock.sleep_ms(UV_SETTLE_MS)
            lit = [spectrum(self.sensor) for _ in range(REPEATS)]
        finally:
            try:
                self.uv(False)
            finally:
                self.pump(False)
        off = {k: median([s[k] for s in dark]) for k in CHANNELS}
        on = {k: median([s[k] for s in lit]) for k in CHANNELS}
        delta = {k: on[k] - off[k] for k in CHANNELS}
        record = {"sensor": "AS7341", "excitationMode": "PAIRED_UV",
                "uvOn": on, "uvOff": off, "fluorescence": delta,
                "repeatCount": REPEATS, "classification": "INCONCLUSIVE",
                "qualityFlags": ["FILL_NOT_VERIFIED", "UV_STATE_NOT_VERIFIED",
                                 "MODEL_NOT_VALIDATED"]}
        if include_raw:
            record["rawUvOff"] = dark
            record["rawUvOn"] = lit
        return record
