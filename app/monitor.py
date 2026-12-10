"""Autonomous POC entry point. Factory hardware enable is not user pairing."""
import json
import os
import time
from app.runtime import SystemClock
from app.sampling import SamplingCycle, CYCLE_MS
from services.measurement_queue import MeasurementQueue
from drivers.as7341 import SpectralSensor
from services.edge_model import load_model, classify
from config import PUMP_PIN, UV_PIN, I2C_SDA, I2C_SCL

def timestamp():
    t = time.gmtime()
    if not 2026 <= t[0] <= 2036:
        return None
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % tuple(t[:6])


def uid():
    return "".join("%02x" % b for b in os.urandom(12))


SETTINGS_PATH = "/blueguard-poc.json"


def save_settings(settings, path=SETTINGS_PATH):
    # Keep the prior configuration intact until a complete write succeeds.
    tmp = path + ".tmp"
    with open(tmp, "w") as stream:
        json.dump(settings, stream)
    if hasattr(os, "replace"):
        os.replace(tmp, path)
    else:
        os.rename(tmp, path)
    if hasattr(os, "sync"):
        os.sync()


def ensure_settings(path=SETTINGS_PATH):
    try:
        with open(path) as stream:
            settings = json.load(stream)
        if isinstance(settings, dict) and settings.get("hardwareRevision") != 5:
            # New sensor and flow timing require fresh physical commissioning.
            settings.update(hardwareRevision=5, hardwareVerified=False,
                            pumpActiveLow=None, uvActiveLow=None, uploadEnabled=False)
            save_settings(settings, path)
        return settings
    except OSError as exc:
        # Only a missing file is a first boot. Do not overwrite damaged
        # or inaccessible settings.
        if not exc.args or exc.args[0] != 2:
            raise
    settings = {
        "hardwareRevision": 5,
        "hardwareVerified": False,
        "uvActiveLow": None,
        "pumpActiveLow": None,
        "apName": "BlueGuard-" + uid()[:8],
        "apPassword": uid(),
        "apn": "internet",
        "uploadEnabled": False,
    }
    save_settings(settings, path)
    return settings


def validate_settings(settings):
    if not isinstance(settings, dict):
        raise ValueError("Invalid device configuration")
    if settings.get("hardwareVerified") is not True:
        raise ValueError("Hardware verification required")
    if settings.get("hardwareRevision") != 5 or any(type(settings.get(k)) is not bool for k in ("pumpActiveLow", "uvActiveLow")):
        raise ValueError("Both relay polarities must be verified")
    if not isinstance(settings.get("apName"), str) or not 1 <= len(settings["apName"].encode()) <= 32:
        raise ValueError("Invalid AP name")
    if not isinstance(settings.get("apPassword"), str) or not 12 <= len(settings["apPassword"]) <= 63:
        raise ValueError("Unique setup AP password required")
    from services.provisioning import validate_settings as validate_apn
    validate_apn({"label": "BlueGuard", "apn": settings.get("apn")})
    if type(settings.get("uploadEnabled")) is not bool:
        raise ValueError("Invalid upload setting")
    return settings


def load_settings(path=SETTINGS_PATH):
    return validate_settings(ensure_settings(path))


def commission_hardware(pump_active_low, uv_active_low, path=SETTINGS_PATH):
    """Explicit one-time confirmation after electrical bench verification.

    Does not touch GPIOs, start sampling, or enable cloud uploads.
    """
    if type(pump_active_low) is not bool or type(uv_active_low) is not bool:
        raise ValueError("Specify both verified relay polarities as booleans")
    settings = ensure_settings(path)
    if not isinstance(settings, dict):
        raise ValueError("Invalid device configuration")
    settings.update(hardwareRevision=5, hardwareVerified=True, pumpActiveLow=pump_active_low, uvActiveLow=uv_active_low)
    validate_settings(settings)
    save_settings(settings, path)
    print("BlueGuard hardware configuration saved. Restart after safe bench setup.")


def startup_settings(path=SETTINGS_PATH, output=print):
    try:
        return load_settings(path)
    except (ValueError, OSError) as exc:
        output("BlueGuard | SAFE_SETUP | " + str(exc))
        output("Configuration: " + path)
        output("No monitoring or relay GPIO initialized. Disconnect loads until verified.")
        output("One-time bench commissioning; this is not pairing.")
        output("Disconnect pump and UV loads; verify wiring, both relay polarities and UV current driver.")
        output("Shell: from app.monitor import commission_hardware")
        output("Shell: commission_hardware(True, True) ONLY if both relays are verified active-low.")
        output("Use False for each verified active-high relay; then restart safely.")
        return None


def relay(pin_number, active_low):
    from machine import Pin
    off = int(active_low)
    pin = Pin(pin_number, Pin.OUT, value=off)
    return lambda enabled: pin.value(1-off if enabled else off)


def run():
    """Autonomous runtime; starts on power-up after one-time commissioning."""
    # No hardware or networking initialization until verified settings exist.
    settings = startup_settings()
    if settings is None:
        return
    from machine import I2C, Pin
    import _thread
    clock = SystemClock()
    pump = relay(PUMP_PIN, settings["pumpActiveLow"])
    uv = None
    stopped = [False]
    try:
        uv = relay(UV_PIN, settings["uvActiveLow"])
        queue = MeasurementQueue()
        # Legacy queues remain on flash and are never uploaded under the new schema.
        boot_id = uid()
        cycle = None
        model = None
        try:
            model = load_model()
            print("Random Forest:", "BENCH_APPROVED" if model.accepted else "NOT_VALIDATED")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            print("Random Forest: no compatible model; collecting calibration data")
        try:
            from services.uplink import worker
            _thread.start_new_thread(worker, (clock, queue, settings, lambda: stopped[0]))
        except Exception:
            print("Uplink unavailable; local monitoring continues")
        print("BlueGuard autonomous AS7341 monitoring | 90-second cycle")
        while True:
            start = clock.ticks_ms()
            try:
                if cycle is None:
                    bus = I2C(0, sda=Pin(I2C_SDA), scl=Pin(I2C_SCL), freq=100000, timeout=50000)
                    sensor = SpectralSensor(bus, clock)
                    cycle = SamplingCycle(clock, pump, sensor, uv)
                record = classify(cycle.run(), model)
                record.update({"schemaVersion": 5, "measurementId": uid(),
                               "measuredAt": timestamp(), "bootId": boot_id,
                               "uptimeTicksMs": clock.ticks_ms()})
                queue.save(record)
                print("Optical record saved", record["measurementId"], record["classification"])
            except Exception as exc:
                cycle = None
                print("Cycle failed:", type(exc).__name__)
            while clock.ticks_diff(clock.ticks_ms(), start) < CYCLE_MS:
                clock.sleep_ms(100)
    finally:
        stopped[0] = True
        try:
            if uv is not None:
                uv(False)
        finally:
            pump(False)
