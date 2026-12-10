"""AS7343 18-slot auto-SMUX MicroPython driver; bench validation required.
Register sequence reference: Adafruit_CircuitPython_AS7343 (MIT),
https://github.com/adafruit/Adafruit_CircuitPython_AS7343 and ams DS001046.
Channels retain native names; never map them to AS7341 wavelengths.
"""
CHANNELS = ("fz", "fy", "fxl", "nir", "vis1a", "vis1b",
            "f2", "f3", "f4", "f6", "vis2a", "vis2b",
            "f1", "f7", "f8", "f5", "vis3a", "vis3b")


class AS7343:
    def __init__(self, bus, clock, address=0x39, gain=5):
        self.bus, self.clock, self.address = bus, clock, address
        self.write(0xBF, self.read(0xBF) | 0x10)
        try:
            if self.read(0x5A) != 0x81:
                raise ValueError("AS7343 ID mismatch")
        finally:
            self.write(0xBF, self.read(0xBF) & ~0x10)
        self.write(0xFA, 8)
        clock.sleep_ms(250)
        self.write(0x80, 1)
        self.write(0xCD, self.read(0xCD) & 0x7F)
        self.write(0x81, 29)
        self.write(0xD4, 599 & 255)
        self.write(0xD5, 599 >> 8)
        self.write(0xC6, (self.read(0xC6) & 0xE0) | gain)
        self.write(0xD6, (self.read(0xD6) & 0x9F) | 0x60)

    def read(self, register):
        return self.bus.readfrom_mem(self.address, register, 1)[0]

    def write(self, register, value):
        self.bus.writeto_mem(self.address, register, bytes((value,)))

    def read_spectrum(self):
        self.write(0x80, 1)
        self.write(0x93, self.read(0x93))
        self.read(0x94)
        try:
            self.write(0x80, 3)
            start = self.clock.ticks_ms()
            while not self.read(0x90) & 0x40:
                if self.clock.ticks_diff(self.clock.ticks_ms(), start) >= 1000:
                    raise OSError("AS7343 timeout")
                self.clock.sleep_ms(5)
            if self.read(0x90) & 0x18:
                raise ValueError("AS7343 saturation")
            self.read(0x94)
            raw = self.bus.readfrom_mem(self.address, 0x95, 36)
            if len(raw) != 36:
                raise OSError("AS7343 short read")
            values = [raw[i] | (raw[i+1] << 8) for i in range(0, 36, 2)]
            if max(values) >= 65535:
                raise ValueError("AS7343 saturation")
            return dict(zip(CHANNELS, values))
        finally:
            self.write(0x80, 1)
