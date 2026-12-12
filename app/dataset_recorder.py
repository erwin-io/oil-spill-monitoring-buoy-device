"""Local, labeled bench records. Never writes to the telemetry queue."""
import json
import os
from config import MAX_RECORD_COUNT
from app.sampling import CYCLE_MS
from services.edge_model import LABELS, vector
from drivers.as7341 import CHANNELS

DATA_DIR = "/data"
DATASET = "/data/calibration_as7341_v7.jsonl"
BASELINE = "/data/baseline_as7341_v7.jsonl"
MAX_DATASET_BYTES = 2 * 1024 * 1024

def validate_text(value, name, optional=False):
    if not isinstance(value, str) or len(value) > 96 or (not optional and not value.strip()):
        raise ValueError("Invalid " + name)
    if any(ord(c) < 32 for c in value):
        raise ValueError("Invalid " + name)
    return value.strip()

def metadata(group, label, water, oil="", concentration=""):
    if label not in LABELS:
        raise ValueError("Invalid ground-truth label")
    return {"sampleGroup": validate_text(group, "independent sample ID"),
            "label": label, "waterType": validate_text(water, "water type"),
            "oilType": validate_text(oil, "oil type", True),
            "concentrationNote": validate_text(concentration, "concentration", True)}

def validate_count(count):
    if type(count) is not int or not 1 <= count <= MAX_RECORD_COUNT:
        raise ValueError("Record count must be 1–30")
    return count

def append_record(record, path=DATASET, folder=DATA_DIR):
    vector(record)
    try:
        os.mkdir(folder)
    except OSError:
        os.listdir(folder)
    line = json.dumps(record) + "\n"
    try:
        size = os.stat(path)[6]
    except OSError as exc:
        if not exc.args or exc.args[0] != 2:
            raise
        size = 0
    if size + len(line.encode()) > MAX_DATASET_BYTES:
        raise OSError("Dataset full; export and archive before continuing")
    # A truncated final line after power loss must be repaired on desktop;
    # never silently discard data or append into a damaged line.
    if size:
        with open(path, "rb") as f:
            f.seek(size - 1)
            if f.read(1) != b"\n":
                raise ValueError("Incomplete dataset line; export and repair first")
    with open(path, "a") as f:
        f.write(line)
    if hasattr(os, "sync"):
        os.sync()

def record_samples(cycle, meta, count, save=append_record, output=print, progress=None):
    validate_count(count)
    meta = metadata(meta["sampleGroup"], meta["label"], meta["waterType"],
                    meta.get("oilType", ""), meta.get("concentrationNote", ""))
    # Each row represents one full production-equivalent acquisition.
    # Repeated cycles use the same group; they are not independent samples.
    for index in range(count):
        start = cycle.clock.ticks_ms()
        if progress is None:
            record = cycle.run(include_raw=True)
        else:
            progress("Acquisition %d/%d" % (index + 1, count))
            record = cycle.run(include_raw=True, progress=progress)
        record.update(meta)
        record["sampleNumber"] = index + 1
        save(record)
        output("Saved %d/%d" % (index + 1, count))
        remaining = CYCLE_MS - cycle.clock.ticks_diff(cycle.clock.ticks_ms(), start)
        if remaining > 0:
            cycle.clock.sleep_ms(remaining)
