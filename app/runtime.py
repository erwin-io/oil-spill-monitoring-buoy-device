"""Portable clock for MicroPython and desktop tests."""
import time

class SystemClock:
    def ticks_ms(self):
        return time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.monotonic() * 1000)

    def ticks_diff(self, now, before):
        return time.ticks_diff(now, before) if hasattr(time, "ticks_diff") else now - before

    def sleep_ms(self, ms):
        if hasattr(time, "sleep_ms"):
            time.sleep_ms(ms)
        else:
            time.sleep(ms / 1000)


class OperationCancelled(Exception):
    pass


class CancellableClock:
    """Cooperative stop during waits; native hardware calls remain bounded by their drivers."""
    def __init__(self, clock, cancelled):
        self.clock, self.cancelled = clock, cancelled

    def ticks_ms(self):
        return self.clock.ticks_ms()

    def ticks_diff(self, now, before):
        return self.clock.ticks_diff(now, before)

    def sleep_ms(self, ms):
        while ms > 0:
            if self.cancelled():
                raise OperationCancelled()
            step = min(ms, 100)
            self.clock.sleep_ms(step)
            ms -= step
        if self.cancelled():
            raise OperationCancelled()
