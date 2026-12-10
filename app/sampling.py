"""One flow-through optical cycle. No cloud or ownership dependency."""
from drivers.as7343 import CHANNELS

FILL_MS = 30000
PUMP_MS = 60000
CYCLE_MS = 90000
PAIR_INTERVAL_MS = 5000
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
    def __init__(self, clock, pump, uv, sensor):
        self.clock, self.pump, self.uv, self.sensor = clock, pump, uv, sensor

    def run(self):
        clock = self.clock
        start = clock.ticks_ms()
        pairs = []

        def elapsed():
            return clock.ticks_diff(clock.ticks_ms(), start)

        def wait_until(ms):
            while elapsed() < ms:
                clock.sleep_ms(min(50, ms - elapsed()))

        try:
            self.uv(False)
            self.pump(True)
            wait_until(FILL_MS)
            target = FILL_MS
            while target <= PUMP_MS - READ_MARGIN_MS:
                wait_until(target)
                if elapsed() > PUMP_MS - READ_MARGIN_MS:
                    break
                self.uv(False)
                clock.sleep_ms(200)
                off = spectrum(self.sensor)
                self.uv(True)
                try:
                    clock.sleep_ms(250)
                    on = spectrum(self.sensor)
                finally:
                    self.uv(False)
                if elapsed() >= PUMP_MS:
                    raise ValueError("Optical sample exceeded pump window")
                pairs.append((off, on))
                target += PAIR_INTERVAL_MS
            wait_until(PUMP_MS)
        finally:
            try:
                self.uv(False)
            finally:
                self.pump(False)
        if len(pairs) < 3:
            raise ValueError("Insufficient valid optical pairs")
        off = {k: median([p[0][k] for p in pairs]) for k in CHANNELS}
        on = {k: median([p[1][k] for p in pairs]) for k in CHANNELS}
        delta = {k: median([p[1][k] - p[0][k] for p in pairs]) for k in CHANNELS}
        return {"sensor": "AS7343", "uvOff": off, "uvOn": on,
                "fluorescence": delta, "repeatCount": len(pairs),
                "classification": "INCONCLUSIVE",
                "qualityFlags": ["FILL_NOT_VERIFIED", "MODEL_NOT_VALIDATED"]}
