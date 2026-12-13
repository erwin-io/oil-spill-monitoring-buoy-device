"""USB serial bench menu. Ctrl+C cancels blocking operations."""
import json
from app.dataset_recorder import (metadata, record_samples, append_record,
                                  BASELINE, validate_count)
from app.sampling import spectrum
from app.runtime import SystemClock
from config import DEFAULT_RECORD_COUNT
from services.edge_model import load_model, LABELS

MENU = ("B = Optical baseline (bench only)\nC = Labeled dataset recording\nW = Clean water calibration (NORMAL)\nE = Empty chamber calibration (pump disconnected)\nD = Empty chamber calibration (motor active; safe setup required)\n"
        "P = Prediction test\nA = Autonomous monitoring\n"
        "H = Hardware diagnostics\nF = Flush water path (60 seconds)\nS = Stop / pump OFF\nQ = Exit to REPL")

def flush(pump, clock, read=input, output=print):
    """Pump-only rinse; no optical acquisition or dataset changes."""
    pump(False)
    output("Flush: 60 seconds with fresh water to separate waste; do not recirculate.")
    output("Use rated, primed pump. Physically disconnect UV with power OFF before flushing.")
    if read("Confirm safe flush setup, no combustible fuel hazard (YES) > ").strip() != "YES":
        output("Flush cancelled; pump OFF.")
        return
    try:
        pump(True)
        for second in range(1, 61):
            clock.sleep_ms(1000)
            output("Flushing: %d / 60 seconds" % second)
    finally:
        pump(False)
    output("Flush completed; pump OFF. Verify water path is clean before sampling.")


def diagnostic(cycle, read=input, output=print):
    output("AS7341 spectrum (UV hardware-powered): " + json.dumps(spectrum(cycle.sensor)))
    output("Pump check requires rated supply and primed pump. UV remains on until main power is cut.")
    choice = read("PUMP / SKIP > ").strip().upper()
    if choice == "SKIP":
        return
    if choice != "PUMP":
        raise ValueError("Unknown diagnostic")
    if read("Confirm safe physical setup (YES) > ").strip() != "YES":
        return
    try:
        cycle.pump(True)
        cycle.clock.sleep_ms(1000)
    finally:
        cycle.pump(False)
    output("One-second pump command complete; verify physical response manually.")

def baseline(cycle, read=input, output=print, save=None):
    kind = read("Reference (CLEAN_FRESHWATER/CLEAN_SEAWATER/KNOWN_OIL) > ").strip().upper()
    if kind not in ("CLEAN_FRESHWATER", "CLEAN_SEAWATER", "KNOWN_OIL"):
        raise ValueError("Unknown reference")
    name = read("Reference preparation ID > ").strip()
    if not name or len(name) > 96:
        raise ValueError("Reference ID required")
    if read("Confirm primed pump, enclosed UV and reference water ready (YES) > ").strip() != "YES":
        return
    record = cycle.run(include_raw=True)
    record.update(referenceType=kind, referenceId=name)
    if save is None:
        append_record(record, BASELINE)
    else:
        save(record)
    output(json.dumps(record))
    output("Baseline saved; review raw UV-on counts manually. Not an automatic calibration pass.")

def calibration(cycle, read=input, output=print, save=append_record):
    group = read("Independent sample preparation ID > ")
    output("Labels: " + ", ".join(LABELS))
    label = read("Ground-truth label > ").strip().upper()
    water = read("Water type > ")
    oil = read("Oil or interference type (optional) > ")
    concentration = read("Concentration / preparation note (optional) > ")
    meta = metadata(group, label, water, oil, concentration)
    raw = read("Number of full acquisitions [%d] > " % DEFAULT_RECORD_COUNT).strip()
    count = validate_count(int(raw) if raw else DEFAULT_RECORD_COUNT)
    output("Each acquisition takes 90 seconds (60 seconds pumping); repeats share the same sample group.")
    if read("Confirm sufficient sample water, primed pump and enclosed UV (YES) > ").strip() != "YES":
        return
    record_samples(cycle, meta, count, save, output)

def clean_water_calibration(cycle, read=input, output=print, save=append_record):
    """Collect explicitly verified NORMAL labels; never auto-train or relabel live data."""
    output("Clean water calibration: use a genuinely clean cuvette, hose and pump.")
    output("Use fresh known oil-free water, separate outlet waste, no recirculation.")
    output("Do not label rinse water or unknown residual contamination as NORMAL.")
    group = read("Independent clean-water preparation ID > ").strip()
    water = read("Water type (DISTILLED/TAP/CLEAN_SEAWATER) > ").strip().upper()
    if water not in ("DISTILLED", "TAP", "CLEAN_SEAWATER"):
        raise ValueError("Choose DISTILLED, TAP or CLEAN_SEAWATER")
    meta = metadata(group, "NORMAL", water, "", "Operator-confirmed oil-free reference")
    raw = read("Number of full acquisitions [%d] > " % DEFAULT_RECORD_COUNT).strip()
    count = validate_count(int(raw) if raw else DEFAULT_RECORD_COUNT)
    output("Same 90-second production cycle; UV must be ON and enclosed.")
    if read("Confirm clean water AND clean primed water path, safe enclosed UV (YES) > ").strip() != "YES":
        output("Clean water calibration cancelled.")
        return
    def save_and_show(record):
        save(record)
        readings = " | ".join("%s: %s" % (key.upper(), record["uvOn"][key])
                              for key in ("f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8"))
        output("NORMAL training sample: " + readings)
    record_samples(cycle, meta, count, save_and_show, output)
    output("Clean-water records saved. Existing oil records retained.")
    output("Export dataset and retrain on desktop; no automatic model change.")


def empty_calibration(cycle, read=input, output=print):
    from app.mode_control import empty_records
    group = read("Independent empty preparation ID > ").strip()
    condition = read("Condition (DRY/DAMP) > ").strip().upper()
    count = int(read("Number of acquisitions [3] > ").strip() or "3")
    if read("Confirm pump physically disconnected, empty clean chamber and enclosed UV (YES) > ").strip() != "YES":
        return
    empty_records(cycle, group, condition, count, output)


def empty_motor_calibration(cycle, read=input, output=print):
    from app.mode_control import empty_motor_records
    cycle.pump(False)
    output("Motor-active empty calibration: keep the clean optical chamber empty and UV enclosed.")
    output("BYPASS = rated primed pump circulates clean water separately from the optical chamber.")
    output("DRY_RATED = manufacturer explicitly permits 60-second dry running at this voltage and duty cycle.")
    output("Do not run a water-lubricated or unverified pump dry.")
    setup = read("Verified pump setup (BYPASS/DRY_RATED) > ").strip().upper()
    if setup not in ("BYPASS", "DRY_RATED"):
        output("Cancelled: safe pump setup not confirmed; pump OFF.")
        return
    group = read("Independent empty preparation ID > ").strip()
    condition = read("Condition (DRY/DAMP) > ").strip().upper()
    count = int(read("Number of acquisitions [3] > ").strip() or "3")
    if read("Confirm safe pump setup, oil-free empty chamber and enclosed UV (YES) > ").strip() != "YES":
        output("Cancelled; pump OFF.")
        return
    empty_motor_records(cycle, group, condition, count, setup, output)


def prediction(cycle, read=input, output=print, loader=load_model):
    model = loader()
    if read("Confirm unseen sample, primed pump and enclosed UV (YES) > ").strip() != "YES":
        return
    record = cycle.run()
    from app.monitor import detection_status, format_oil_prediction
    result = detection_status(record, model)
    output(format_oil_prediction(result))
    output("AS7341: " + " | ".join("%s: %s" % (key.upper(), result["uvOn"].get(key, "-"))
                                  for key in ("f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8")))
    output("Quality flags: " + (", ".join(result["qualityFlags"]) or "NONE"))
    output("Model score is not measured accuracy; unapproved candidates are experimental only.")

def menu(cycle_factory, pump, autonomous, read=input, output=print):
    while True:
        try:
            pump(False)
            output("BlueGuard V7 | AS7341 256x / 200.16 ms | continuous UV")
            output(MENU)
            cmd = read("COMMAND > ").strip().upper()
            if cmd == "Q":
                return
            if cmd == "S":
                output("STOPPED; pump OFF; UV remains hardware-powered")
                continue
            if cmd == "F":
                flush(pump, SystemClock(), read, output)
                continue
            if cmd == "A":
                if read("Confirm autonomous operation is safe (YES) > ").strip() == "YES":
                    output("Autonomous mode; Ctrl+C stops and returns to menu.")
                    autonomous()
                continue
            actions = {"B": baseline, "C": calibration, "W": clean_water_calibration,
                       "P": prediction, "H": diagnostic, "E": empty_calibration,
                       "D": empty_motor_calibration}
            if cmd not in actions:
                output("Unknown command")
                continue
            actions[cmd](cycle_factory(), read, output)
        except KeyboardInterrupt:
            output("STOPPED; pump OFF; UV remains hardware-powered")
        except EOFError:
            return
        except Exception as exc:
            output("Operation failed: " + type(exc).__name__ + ": " + str(exc))
        finally:
            pump(False)
