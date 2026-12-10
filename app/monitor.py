"""Autonomous POC entry point. Factory hardware enable is not user pairing."""
import json
import os
import time
from app.runtime import SystemClock
from app.sampling import SamplingCycle, CYCLE_MS
from services.measurement_queue import MeasurementQueue
from drivers.as7343 import AS7343
from config import PUMP_PIN, UV_PIN, I2C_SDA, I2C_SCL

def timestamp():
    t = time.gmtime()
    if not 2026 <= t[0] <= 2036:
        return None
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % tuple(t[:6])


def uid():
    return "".join("%02x" % b for b in os.urandom(12))


def load_settings(path="/blueguard-poc.json"):
    with open(path) as f:
        settings = json.load(f)
    if settings.get("hardwareVerified") is not True:
        raise ValueError("Hardware verification required")
    for name in ("pumpActiveLow", "uvActiveLow"):
        if type(settings.get(name)) is not bool:
            raise ValueError("Relay polarity must be verified")
    if not isinstance(settings.get("apName"), str) or not 1 <= len(settings["apName"].encode()) <= 32:
        raise ValueError("Invalid AP name")
    if not isinstance(settings.get("apPassword"), str) or not 12 <= len(settings["apPassword"]) <= 63:
        raise ValueError("Unique setup AP password required")
    from services.provisioning import validate_settings
    validate_settings({"label": "BlueGuard", "apn": settings["apn"]})
    return settings


def relay(pin_number, active_low):
    from machine import Pin
    off = int(active_low)
    pin = Pin(pin_number, Pin.OUT, value=off)
    return lambda enabled: pin.value(1-off if enabled else off)


def run():
    from machine import I2C, Pin
    import _thread
    clock = SystemClock()
    # Do not guess relay polarity or energize unverified pins.
    settings = load_settings()
    pump = relay(PUMP_PIN, settings["pumpActiveLow"])
    uv = None
    try:
        uv = relay(UV_PIN, settings["uvActiveLow"])
        queue = MeasurementQueue()
        boot_id = uid()
        cycle = None
        try:
            from services.uplink import worker
            _thread.start_new_thread(worker, (clock, queue, settings))
        except Exception:
            print("Uplink unavailable; local monitoring continues")
        print("BlueGuard autonomous optical monitoring")
        while True:
            start = clock.ticks_ms()
            try:
                if cycle is None:
                    bus = I2C(0, sda=Pin(I2C_SDA), scl=Pin(I2C_SCL), freq=100000, timeout=50000)
                    sensor = AS7343(bus, clock)
                    cycle = SamplingCycle(clock, pump, uv, sensor)
                record = cycle.run()
                record.update({"schemaVersion": 1, "measurementId": uid(),
                               "measuredAt": timestamp(), "bootId": boot_id,
                               "uptimeTicksMs": clock.ticks_ms()})
                queue.save(record)
                print("Optical record saved", record["measurementId"])
            except Exception as exc:
                cycle = None
                print("Cycle failed:", type(exc).__name__)
            while clock.ticks_diff(clock.ticks_ms(), start) < CYCLE_MS:
                clock.sleep_ms(100)
    finally:
        try:
            if uv is not None:
                uv(False)
        finally:
            pump(False)
