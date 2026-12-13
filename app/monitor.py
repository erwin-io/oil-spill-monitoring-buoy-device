"""Autonomous POC entry point. Factory hardware enable is not user pairing."""
import json
import os
import time
from app.runtime import SystemClock, CancellableClock, OperationCancelled
from app.sampling import SamplingCycle, CYCLE_MS
from services.measurement_queue import MeasurementQueue
from drivers.as7341 import SpectralSensor
from services.edge_model import load_model, classify
from config import PUMP_PIN, I2C_SDA, I2C_SCL, MEASUREMENT_SCHEMA

def timestamp(clock_synchronized=False):
    # A plausible calendar year alone does not establish a valid RTC.
    if not clock_synchronized:
        return None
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
        if isinstance(settings, dict) and settings.get("hardwareRevision") != 6:
            # New sensor and flow timing require fresh physical commissioning.
            settings.update(hardwareRevision=6, hardwareVerified=False,
                            pumpActiveLow=None, uploadEnabled=False)
            settings.pop("uvActiveLow", None)
            settings["measurementSchema"] = MEASUREMENT_SCHEMA
            save_settings(settings, path)
        elif isinstance(settings, dict) and settings.get("measurementSchema") != MEASUREMENT_SCHEMA:
            # Optical-only migration: preserve electrical commissioning and calibration mode.
            settings.update(measurementSchema=MEASUREMENT_SCHEMA, uploadEnabled=False)
            save_settings(settings, path)
        return settings
    except OSError as exc:
        # Only a missing file is a first boot. Do not overwrite damaged
        # or inaccessible settings.
        if not exc.args or exc.args[0] != 2:
            raise
    settings = {
        "hardwareRevision": 6,
        "measurementSchema": MEASUREMENT_SCHEMA,
        "hardwareVerified": False,
        "pumpActiveLow": None,
        "apName": "BlueGuard-" + uid()[:8],
        "apPassword": "12345678",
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
    if settings.get("hardwareRevision") != 6 or type(settings.get("pumpActiveLow")) is not bool:
        raise ValueError("Pump relay polarity must be verified")
    if not isinstance(settings.get("apName"), str) or not 1 <= len(settings["apName"].encode()) <= 32:
        raise ValueError("Invalid AP name")
    from services.wifi_setup import valid_ap_password
    if not valid_ap_password(settings.get("apPassword")):
        raise ValueError("Valid protected AP password required")
    from services.provisioning import validate_settings as validate_apn
    validate_apn({"label": "BlueGuard", "apn": settings.get("apn")})
    if type(settings.get("uploadEnabled")) is not bool:
        raise ValueError("Invalid upload setting")
    return settings


def load_settings(path=SETTINGS_PATH):
    return validate_settings(ensure_settings(path))


def commission_hardware(pump_active_low, path=SETTINGS_PATH):
    """Explicit one-time confirmation after electrical bench verification.

    Does not touch GPIOs, start sampling, or enable cloud uploads.
    """
    if type(pump_active_low) is not bool:
        raise ValueError("Specify verified pump relay polarity as a boolean")
    settings = ensure_settings(path)
    if not isinstance(settings, dict):
        raise ValueError("Invalid device configuration")
    settings.update(hardwareRevision=6, hardwareVerified=True, pumpActiveLow=pump_active_low)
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
        output("Disconnect pump and UV loads; verify pump polarity, rated continuous UV driver and enclosure.")
        output("Shell: from app.monitor import commission_hardware")
        output("Shell: commission_hardware(True) ONLY if pump relay is verified active-low.")
        output("Use False for verified active-high pump relay. UV is hardware-powered; cut main power to extinguish.")
        return None


class PumpDeadline:
    """Best-effort independent timer cutout, latched until reboot.

    ESP32 MicroPython timer callbacks can be delayed by a stalled VM.
    This is not a hardware safety interlock.
    """
    def __init__(self, pin, off, timer, one_shot):
        self.pin, self.off, self.timer = pin, off, timer
        self.one_shot = one_shot
        self.tripped = False
        self.pin.value(self.off)

    def expire(self, timer):
        self.pin.value(self.off)
        self.tripped = True

    def check(self):
        if self.tripped:
            raise RuntimeError("Pump deadline exceeded; restart only after checking hardware")

    def __call__(self, enabled):
        if not enabled:
            # De-energize before cancelling timer, even on exceptions.
            self.pin.value(self.off)
            self.timer.deinit()
            return
        self.check()
        self.pin.value(self.off)
        self.timer.deinit()
        self.timer.init(period=62000, mode=self.one_shot, callback=self.expire)
        try:
            self.check()
            self.pin.value(1 - self.off)
            self.check()
        except BaseException:
            self.pin.value(self.off)
            self.timer.deinit()
            raise


def relay(pin_number, active_low):
    from machine import Pin, Timer
    off = int(active_low)
    pin = Pin(pin_number, Pin.OUT, value=off)
    return PumpDeadline(pin, off, Timer(0), Timer.ONE_SHOT)


def oil_check_status(flags, reported=None):
    rejected = ("SPECTRUM_OUTSIDE_TRAINING_RANGE", "LOW_MODEL_CONFIDENCE",
                "MODEL_INPUT_INVALID", "SENSOR_ERROR", "SATURATED")
    if reported == "OIL_CHECK_RETEST" or any(flag in rejected for flag in flags):
        return "OIL_CHECK_RETEST"
    return "OIL_CHECK_UNVERIFIED"


def oil_check_label(status):
    return ("Oil check: retest needed" if status == "OIL_CHECK_RETEST"
            else "Oil check: not verified")


def detection_status(record, model):
    """Preserve experimental signal separately from the official V7 oil check."""
    label, score, reason = (None, None, "MODEL_UNAVAILABLE") if model is None else model.assess(record)
    # Official classification uses only the guarded assessment.
    classify(record, model, (label, score, reason))
    # For the bench display only, expose the raw binary candidate even
    # when support/confidence gates reject it. Never persist this as truth.
    if model is not None and reason in ("SPECTRUM_OUTSIDE_TRAINING_RANGE", "LOW_MODEL_CONFIDENCE"):
        try:
            raw_label, raw_score = model.predict(record)
            if raw_label in ("NORMAL", "PETROLEUM_OIL"):
                label, score = raw_label, raw_score
        except (ValueError, KeyError, TypeError, MemoryError):
            pass
    # Bench approval is not independent field validation. Never publish a
    # definitive oil/clean-water result from V7, even for an approved model.
    record["classification"] = oil_check_status(record["qualityFlags"])
    signal = {"PETROLEUM_OIL": "OIL_LIKE_SIGNAL", "NORMAL": "NO_OIL_LIKE_SIGNAL"}.get(label)
    if signal is not None:
        record["oilSignal"] = signal
    return {"classification": record["classification"], "candidateLabel": label,
            "modelScore": score, "predictionReason": reason,
            "benchValidated": bool(model and model.accepted),
            "qualityFlags": record["qualityFlags"], "uvOn": record["uvOn"]}


def format_oil_prediction(status):
    """Plain language official status first; actual candidate is experimental."""
    label = status.get("candidateLabel")
    signal = {"PETROLEUM_OIL": "OIL", "NORMAL": "NO OIL"}.get(label)
    score = status.get("modelScore")
    flags = status.get("qualityFlags", [])
    reason = status.get("predictionReason")
    check = oil_check_status(flags + ([reason] if reason else []), status.get("classification"))
    lines = [("Oil prediction: " + signal) if signal is not None else "Oil prediction unavailable",
             oil_check_label(check),
             "Model score: " + ("%.2f%%" % (score * 100) if score is not None else "N/A")]
    if reason:
        lines.append("Reliability: REJECTED - DO NOT USE AS CONFIRMED DETECTION")
        lines.append("Reason: " + reason)
    lines.append("Result type: EXPERIMENTAL MODEL PREDICTION (NOT VALIDATED)")
    return "\n".join(lines)


def format_live_result(status, measurement_id, saved):
    """Readable oil-check status, with separate diagnostic signal and score."""
    net = status.get("network", {})
    ap, sta = net.get("ap", {}), net.get("sta", {})
    lte = net.get("lte", {})
    def on_off(value):
        return "ON" if value is True else ("OFF" if value is False else "UNKNOWN")
    def connected(value):
        return "CONNECTED" if value is True else ("DISCONNECTED" if value is False else "UNKNOWN")
    readings = status.get("uvOn", {})
    spectrum = " | ".join("%s: %s" % (key.upper(), readings.get(key, "-"))
                          for key in ("f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8"))
    return "\n".join((
        "========== LIVE DETECTION ==========",
        format_oil_prediction(status),
        "AS7341: " + spectrum,
        "Selected connectivity: %s" % (net.get("selectedMode") or "UNKNOWN"),
        "Network: %s | AP: %s | STA: %s / %s" %
        (net.get("route", "UNKNOWN"), on_off(ap.get("active")),
         on_off(sta.get("active")), connected(sta.get("connected"))),
        "AP IP: %s | STA IP: %s" % (ap.get("ip") or "-", sta.get("ip") or "-"),
        "LTE: %s | IP: %s | Last measured RSSI: %s" %
        (lte.get("state", "UNKNOWN"), lte.get("ip") or "-",
         str(lte["signalStrengthDbm"]) + " dBm" if lte.get("signalStrengthDbm") is not None else "N/A"),
        "Cloud upload: " + ("ENABLED" if status.get("uploadEnabled") else "DISABLED"),
        "Local record: " + ("PENDING" if saved is None else ("SAVED" if saved else "NOT SAVED")),
        "Measurement ID: " + measurement_id,
        "Quality flags: " + (", ".join(status.get("qualityFlags", [])) or "NONE"),
        "====================================",
    ))


def publish_live_result(status, record, queue, output=print):
    """Do not hide live predictions behind slow or failed flash writes."""
    output(format_live_result(status, record["measurementId"], None))
    try:
        queue.save(record)
    except Exception as exc:
        output("Local record: NOT SAVED (" + type(exc).__name__ + ")")
        return False
    output("Local record: SAVED")
    return True


class NetworkRuntime:
    """Fixed AP and uplink workers, independent of main-thread hardware operations."""
    def __init__(self, settings, clock, control=None):
        self.control = control
        self.settings = settings
        self.clock = clock
        self.queue = MeasurementQueue()
        self.stopped = False
        self.started = False
        self.portal = None
        self.status = {"route": "UNKNOWN", "phase": "NOT_STARTED",
                       "ap": {"active": None}, "sta": {"active": None, "connected": None}}

    def update(self, status):
        self.status = status

    def start(self):
        if self.started or self.stopped:
            return
        self.started = True
        try:
            import _thread
            from services.uplink import worker, portal_worker, PortalState
            self.portal = PortalState()
            print("BlueGuard boot: scheduling AP worker")
            _thread.start_new_thread(portal_worker, (self.clock, self.settings,
                                                   lambda: self.stopped, self.control, self.portal))
        except Exception:
            self.status["phase"] = "AP_WORKER_START_FAILED"
            print("AP worker unavailable; local monitoring continues")
            if self.portal is None:
                return
            # A failed AP worker does not prevent LTE startup.
        try:
            print("BlueGuard boot: scheduling uplink worker")
            _thread.start_new_thread(worker, (self.clock, self.queue, self.settings,
                                             lambda: self.stopped, self.update, self.portal))
        except Exception:
            self.status["phase"] = "UPLINK_WORKER_START_FAILED"
            print("Uplink worker unavailable; AP and local monitoring continue")
        print("BlueGuard boot: local runtime ready")

    def stop(self):
        self.stopped = True


def run(network=None, pump=None, cancelled=None, progress=print):
    """Standalone sensing or menu sensing sharing the boot network worker."""
    settings = network.settings if network is not None else startup_settings()
    if settings is None:
        return
    from machine import I2C, Pin
    clock = network.clock if network is not None else SystemClock()
    if cancelled is not None:
        clock = CancellableClock(clock, cancelled)
    if pump is None:
        pump = relay(PUMP_PIN, settings["pumpActiveLow"])
    owns_network = network is None
    try:
        if owns_network:
            network = NetworkRuntime(settings, clock)
        network.start()
        queue = network.queue
        # Legacy queues remain on flash and are never uploaded under the new schema.
        boot_id = uid()
        cycle = None
        model = None
        try:
            model = load_model()
            print("Random Forest:", "BENCH_APPROVED" if model.accepted else "NOT_VALIDATED")
        except MemoryError:
            import gc
            gc.collect()
            print("Random Forest: insufficient heap; collecting calibration data")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            print("Random Forest: no compatible model; collecting calibration data")
        print("BlueGuard V7 AS7341 monitoring | 256x / 200.16 ms | 90-second cycle | continuous UV (hardware-powered)")
        while cancelled is None or not cancelled():
            start = clock.ticks_ms()
            try:
                print("Cycle started")
                if cycle is None:
                    print("Initializing AS7341 I2C")
                    bus = I2C(0, sda=Pin(I2C_SDA), scl=Pin(I2C_SCL), freq=100000, timeout=50000)
                    sensor = SpectralSensor(bus, clock)
                    cycle = SamplingCycle(clock, pump, sensor)
                    print("AS7341 initialized")
                clock.sleep_ms(0)
                record = cycle.run(progress=progress)
                record.update({"measurementId": uid(),
                               "measuredAt": timestamp(getattr(network.portal, "clock_synchronized", False) is True), "bootId": boot_id,
                               "uptimeTicksMs": clock.ticks_ms()})
                print("Running Random Forest prediction")
                result = detection_status(record, model)
                if network.control is not None:
                    signal = {"OIL_LIKE_SIGNAL": "OIL", "NO_OIL_LIKE_SIGNAL": "NO OIL"}.get(record.get("oilSignal"))
                    display = (signal + " - experimental; " + oil_check_label(record["classification"])) if signal else "Oil prediction unavailable"
                    network.control.record_oil_check(display, record["measuredAt"])
                print("Prediction complete")
                result["network"] = network.status
                result["uploadEnabled"] = settings["uploadEnabled"]
                publish_live_result(result, record, queue, progress)
            except OperationCancelled:
                return "CANCELLED"
            except Exception as exc:
                pump(False)
                print("Cycle failed:", type(exc).__name__, str(exc))
                progress("Monitoring stopped; pump OFF command issued. Check hardware before restarting.")
                return "FAULT"
            remaining = max(0, CYCLE_MS - clock.ticks_diff(clock.ticks_ms(), start))
            print("Pump OFF; next cycle in approximately %d seconds" % ((remaining + 999) // 1000))
            while clock.ticks_diff(clock.ticks_ms(), start) < CYCLE_MS:
                clock.sleep_ms(100)
        return "CANCELLED"
    except OperationCancelled:
        return "CANCELLED"
    finally:
        pump(False)
        if owns_network and network is not None:
            network.stop()
