"""USB serial bench menu. Ctrl+C cancels blocking operations."""
import json
from app.dataset_recorder import (metadata, record_samples, append_record,
                                  BASELINE, validate_count)
from app.sampling import spectrum
from config import DEFAULT_RECORD_COUNT
from services.edge_model import load_model, classify, LABELS

MENU = ("B = Optical baseline (bench only)\nC = Labeled dataset recording\n"
        "P = Prediction test\nA = Autonomous monitoring\n"
        "H = Hardware diagnostics\nS = Stop / outputs OFF\nQ = Exit to REPL")

def off(pump, uv):
    try:
        uv(False)
    finally:
        pump(False)

def diagnostic(cycle, read=input, output=print):
    output("AS7343 dark reading: " + json.dumps(spectrum(cycle.sensor)))
    output("Relay checks require rated supply, primed pump and enclosed UV.")
    choice = read("PUMP / UV / SKIP > ").strip().upper()
    if choice == "SKIP":
        return
    if choice not in ("PUMP", "UV"):
        raise ValueError("Unknown diagnostic")
    if read("Confirm safe physical setup (YES) > ").strip() != "YES":
        return
    selected = cycle.pump if choice == "PUMP" else cycle.uv
    try:
        selected(True)
        cycle.clock.sleep_ms(1000)
    finally:
        off(cycle.pump, cycle.uv)
    output("One-second relay command complete; verify physical response manually.")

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
    output("Baseline saved; review raw counts and fluorescence manually. Not an automatic calibration pass.")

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

def prediction(cycle, read=input, output=print, loader=load_model):
    model = loader()
    if read("Confirm unseen sample, primed pump and enclosed UV (YES) > ").strip() != "YES":
        return
    record = cycle.run()
    if model.accepted:
        classify(record, model)
    label, score = model.predict(record)
    output(json.dumps({"classification": record["classification"],
                       "candidateLabel": label, "modelScore": score,
                       "benchValidated": model.accepted,
                       "qualityFlags": record["qualityFlags"],
                       "fluorescence": record["fluorescence"]}))
    output("Model score is not measured accuracy; unapproved candidates are experimental only.")

def menu(cycle_factory, pump, uv, autonomous, read=input, output=print):
    while True:
        try:
            off(pump, uv)
            output(MENU)
            cmd = read("COMMAND > ").strip().upper()
            if cmd == "Q":
                return
            if cmd == "S":
                output("STOPPED; outputs commanded OFF")
                continue
            if cmd == "A":
                if read("Confirm autonomous operation is safe (YES) > ").strip() == "YES":
                    output("Autonomous mode; Ctrl+C stops and returns to menu.")
                    autonomous()
                continue
            actions = {"B": baseline, "C": calibration, "P": prediction, "H": diagnostic}
            if cmd not in actions:
                output("Unknown command")
                continue
            actions[cmd](cycle_factory(), read, output)
        except KeyboardInterrupt:
            output("STOPPED; outputs commanded OFF")
        except EOFError:
            return
        except Exception as exc:
            output("Operation failed: " + type(exc).__name__ + ": " + str(exc))
        finally:
            off(pump, uv)
