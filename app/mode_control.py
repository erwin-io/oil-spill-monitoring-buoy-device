"""Persistent operation mode; AP thread queues actions, main thread alone drives hardware."""
import _thread
from app.runtime import SystemClock, CancellableClock, OperationCancelled

AUTO = "AUTO"
MAINTENANCE = "MAINTENANCE"
EMPTY_DATASET = "/data/calibration_empty_v7.jsonl"


def current_mode(settings):
    return MAINTENANCE if settings.get("bootMode") in ("calibration", "maintenance") else AUTO


def serial_selected(settings):
    return settings.get("bootMode") == "calibration" or settings.get("maintenanceInterface") == "serial"


def set_mode(mode, interface="web", path=None):
    """Call only from idle USB REPL; persist mode, then reset explicitly."""
    from app.monitor import load_settings, save_settings, SETTINGS_PATH
    path = SETTINGS_PATH if path is None else path
    if mode not in (AUTO, MAINTENANCE) or interface not in ("serial", "web"):
        raise ValueError("Invalid mode/interface")
    settings = load_settings(path)
    persist_mode(settings, mode, interface, path)
    print("Mode saved:", mode, interface if mode == MAINTENANCE else "")
    return mode


def persist_mode(settings, mode, interface="web", path=None):
    from app.monitor import save_settings, SETTINGS_PATH
    updated = dict(settings)
    if mode == AUTO:
        updated.pop("bootMode", None)
        updated.pop("maintenanceInterface", None)
    elif mode == MAINTENANCE:
        updated.update(bootMode="maintenance", maintenanceInterface=interface)
    else:
        raise ValueError("Invalid mode")
    save_settings(updated, SETTINGS_PATH if path is None else path)
    # Keep credentials and network settings available to the uplink thread.
    for key in ("bootMode", "maintenanceInterface"):
        if key in updated:
            settings[key] = updated[key]
        else:
            settings.pop(key, None)


def empty_records(cycle, group, condition, count, output=print, save=None):
    """Same optics, no pump ON. Caller must confirm pump physically disconnected."""
    from app.dataset_recorder import append_record, validate_count, validate_text
    from app.sampling import SamplingCycle, CYCLE_MS
    group = validate_text(group, "sample ID")
    if condition not in ("DRY", "DAMP"):
        raise ValueError("Choose DRY or DAMP")
    validate_count(count)
    cycle.pump(False)
    dry = SamplingCycle(cycle.clock, lambda enabled: None, cycle.sensor)
    for i in range(count):
        start = dry.clock.ticks_ms()
        output("EMPTY acquisition %d/%d; pump remains OFF" % (i + 1, count))
        def dry_progress(message):
            if message.startswith("AS7341:"):
                output(message)
        record = dry.run(include_raw=True, progress=dry_progress)
        record.update(sampleGroup=group, label="EMPTY", waterType="AIR", oilType="",
                      concentrationNote=condition, sampleNumber=i + 1)
        if save is None:
            append_record(record, EMPTY_DATASET)
        else:
            save(record)
        output("EMPTY saved %d/%d: %s" % (i + 1, count, record["uvOn"]))
        remaining = CYCLE_MS - dry.clock.ticks_diff(dry.clock.ticks_ms(), start)
        if i + 1 < count and remaining > 0:
            dry.clock.sleep_ms(remaining)
    cycle.pump(False)


def empty_motor_records(cycle, group, condition, count, pump_setup, output=print, save=None):
    """Serial-only, operator-confirmed empty optical path with a safe operating pump."""
    from app.dataset_recorder import append_record, validate_count, validate_text
    from app.sampling import CYCLE_MS
    cycle.pump(False)
    group = validate_text(group, "sample ID")
    if condition not in ("DRY", "DAMP"):
        raise ValueError("Choose DRY or DAMP")
    if pump_setup not in ("BYPASS", "DRY_RATED"):
        raise ValueError("Verified safe pump setup required")
    validate_count(count)
    try:
        for i in range(count):
            start = cycle.clock.ticks_ms()
            output("EMPTY MOTOR acquisition %d/%d; pump ON for production cycle" % (i + 1, count))
            def progress(message):
                if message.startswith("AS7341:") or message.startswith("Pump OFF"):
                    output(message)
                elif message.startswith("Pump ON"):
                    output("Pump ON command; optical chamber must remain empty")
            record = cycle.run(include_raw=True, progress=progress)
            record.update(sampleGroup=group, label="EMPTY", waterType="AIR", oilType="",
                          concentrationNote=condition, sampleNumber=i + 1,
                          pumpMode="ON", pumpSetup=pump_setup)
            if save is None:
                append_record(record, EMPTY_DATASET)
            else:
                save(record)
            output("EMPTY MOTOR saved %d/%d: %s" % (i + 1, count, record["uvOn"]))
            remaining = CYCLE_MS - cycle.clock.ticks_diff(cycle.clock.ticks_ms(), start)
            if i + 1 < count and remaining > 0:
                cycle.clock.sleep_ms(remaining)
    finally:
        cycle.pump(False)


def validate_job(fields):
    from app.dataset_recorder import metadata, validate_count, validate_text
    action = fields.get("action")
    if fields.get("confirm") != "YES":
        raise ValueError("Safety confirmation YES required")
    if action == "flush":
        return (action, {})
    count = validate_count(int(fields.get("count", "3")))
    group = validate_text(fields.get("group", ""), "sample ID")
    if action == "empty":
        condition = fields.get("condition")
        if condition not in ("DRY", "DAMP"):
            raise ValueError("Invalid empty condition")
        return (action, {"group": group, "condition": condition, "count": count})
    if action not in ("water", "oil"):
        raise ValueError("Unknown operation")
    water = fields.get("water")
    if water not in ("DISTILLED", "TAP", "CLEAN_SEAWATER"):
        raise ValueError("Invalid water type")
    oil = fields.get("oil", "") if action == "oil" else ""
    if action == "oil" and not oil.strip():
        raise ValueError("Oil type required")
    meta = metadata(group, "NORMAL" if action == "water" else "PETROLEUM_OIL",
                    water, oil, fields.get("note", ""))
    return (action, {"meta": meta, "count": count})


class ModeControl:
    def __init__(self, settings):
        self.settings = settings
        self.mode = current_mode(settings)
        self.lock = _thread.allocate_lock()
        self.pending = None
        self.busy = False
        self.active = None
        self.cancel = False
        self.message = "Ready"
        self.last_oil_check = "Awaiting oil check"
        self.last_oil_check_at = None
        self.fault = False

    def snapshot(self):
        with self.lock:
            return {"mode": self.mode, "busy": self.busy, "pending": self.pending is not None,
                    "message": self.message, "fault": self.fault,
                    "lastOilCheck": self.last_oil_check, "lastOilCheckAt": self.last_oil_check_at}

    def record_oil_check(self, label, measured_at):
        with self.lock:
            self.last_oil_check = label
            self.last_oil_check_at = measured_at

    def stopped(self):
        with self.lock:
            return self.cancel

    def report(self, message):
        print(message)
        with self.lock:
            self.message = str(message)[-1200:]

    def request(self, fields):
        action = fields.get("action")
        if fields.get("confirm") != "YES":
            raise ValueError("Type YES to confirm")
        if action == "maintenance":
            with self.lock:
                if self.mode == AUTO:
                    self.pending = ("maintenance", {})
                    self.cancel = True
                    self.message = "Stopping autonomous cycle"
                    return
                raise ValueError("Already in maintenance")
        if action == "stop":
            with self.lock:
                if self.mode != MAINTENANCE:
                    raise ValueError("Switch to maintenance to stop automatic monitoring")
                if self.active in ("auto", "maintenance"):
                    raise ValueError("Mode transition underway; refresh status")
                self.cancel = True
                self.pending = None
                self.message = "Stopping maintenance operation"
                return
        job = ("auto", {}) if action == "auto" else validate_job(fields)
        with self.lock:
            if self.mode != MAINTENANCE or self.busy or self.pending is not None:
                raise ValueError("Maintenance must be idle")
            if self.fault:
                raise ValueError("Fault latched; inspect hardware and restart safely")
            self.pending = job
            self.cancel = False
            self.message = "Request queued"

    def begin_pending(self):
        with self.lock:
            job = self.pending
            self.pending = None
            if job is not None:
                self.busy = True
                self.active = job[0]
                self.cancel = False
            return job

    def finish(self, message):
        with self.lock:
            self.busy = False
            self.active = None
            self.message = message

    def change_mode(self, mode):
        persist_mode(self.settings, mode)
        with self.lock:
            self.mode = mode

    def execute(self, job, pump, clock):
        from app.terminal import flush
        from app.dataset_recorder import record_samples
        from app.sampling import SamplingCycle
        from config import I2C_SDA, I2C_SCL
        from machine import I2C, Pin
        from drivers.as7341 import SpectralSensor
        action, args = job
        clock = CancellableClock(clock, self.stopped)
        clock.sleep_ms(0)
        if action == "flush":
            flush(pump, clock, lambda prompt: "YES", self.report)
            return
        sensor = SpectralSensor(I2C(0, sda=Pin(I2C_SDA), scl=Pin(I2C_SCL),
                                    freq=100000, timeout=50000), clock)
        cycle = SamplingCycle(clock, pump, sensor)
        if action == "empty":
            empty_records(cycle, args["group"], args["condition"], args["count"], self.report)
        else:
            def collect(record):
                from app.dataset_recorder import append_record
                append_record(record)
                self.report("Spectrum: " + str(record["uvOn"]))
            record_samples(cycle, args["meta"], args["count"], collect, self.report,
                           progress=self.report)

    def serve(self):
        from app.monitor import NetworkRuntime, relay, run
        from config import PUMP_PIN
        clock = SystemClock()
        print("BlueGuard boot: initializing pump OFF")
        pump = relay(PUMP_PIN, self.settings["pumpActiveLow"])
        print("BlueGuard boot: opening measurement queue")
        network = NetworkRuntime(self.settings, clock, self)
        try:
            network.start()
            while True:
                job = self.begin_pending()
                if job is not None:
                    try:
                        if job[0] in ("auto", "maintenance"):
                            self.change_mode(AUTO if job[0] == "auto" else MAINTENANCE)
                        else:
                            self.execute(job, pump, clock)
                        self.finish("Completed: " + job[0])
                    except OperationCancelled:
                        self.finish("Cancelled; pump OFF command")
                    except Exception as exc:
                        with self.lock:
                            self.fault = True
                        self.finish("Fault: " + type(exc).__name__ + "; inspect hardware")
                    finally:
                        pump(False)
                elif self.mode == AUTO and not self.fault:
                    with self.lock:
                        self.busy = True
                    result = run(network=network, pump=pump, cancelled=self.stopped, progress=self.report)
                    pump(False)
                    if result == "FAULT":
                        with self.lock:
                            self.fault = True
                            self.pending = None
                        self.change_mode(MAINTENANCE)
                        self.finish("Sampling fault; maintenance mode. Inspect hardware.")
                    else:
                        self.finish("Automatic monitoring stopped")
                else:
                    clock.sleep_ms(100)
        finally:
            pump(False)
            network.stop()
