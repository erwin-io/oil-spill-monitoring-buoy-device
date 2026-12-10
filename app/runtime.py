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
