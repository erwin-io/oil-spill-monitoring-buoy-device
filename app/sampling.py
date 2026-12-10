"""One flow-through optical cycle with externally powered continuous UV."""
from drivers.as7343 import CHANNELS

FILL_MS = 30000
PUMP_MS = 60000
CYCLE_MS = 90000
READ_INTERVAL_MS = 5000
READ_MARGIN_MS = 3000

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

    def run(self):
        clock = self.clock
        start = clock.ticks_ms()
        readings = []

        def elapsed():
            return clock.ticks_diff(clock.ticks_ms(), start)

        def wait_until(ms):
            while elapsed() < ms:
                clock.sleep_ms(min(50, ms - elapsed()))

        try:
            self.pump(True)
            wait_until(FILL_MS)
            for target in range(FILL_MS, PUMP_MS - READ_MARGIN_MS + 1, READ_INTERVAL_MS):
                wait_until(target)
                if elapsed() > PUMP_MS - READ_MARGIN_MS:
                    break
                reading = spectrum(self.sensor)
                if elapsed() >= PUMP_MS:
                    raise ValueError("Optical sample exceeded pump window")
                readings.append(reading)
            wait_until(PUMP_MS)
        finally:
            self.pump(False)
        if len(readings) < 3:
            raise ValueError("Insufficient valid spectra")
        on = {k: median([s[k] for s in readings]) for k in CHANNELS}
        return {"sensor": "AS7343", "excitationMode": "CONTINUOUS_UV",
                "uvOn": on, "repeatCount": len(readings),
                "classification": "INCONCLUSIVE",
                "qualityFlags": ["FILL_NOT_VERIFIED", "UV_STATE_NOT_VERIFIED",
                                 "NO_DARK_SUBTRACTION", "MODEL_NOT_VALIDATED"]}
