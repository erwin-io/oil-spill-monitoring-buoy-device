"""Bounded AS7341 Random Forest inference; no bundled/fabricated model."""
import gc
import json
import math
import os
from drivers.as7341 import CHANNELS
from config import MEASUREMENT_SCHEMA, optical_profile

MODEL_PATH = "/blueguard-random-forest-v7.json"
LABELS = ("NORMAL", "PETROLEUM_OIL", "INTERFERENCE")
FEATURES = tuple("uvOn_" + channel for channel in CHANNELS)
MAX_BYTES = 160000

def vector(record):
    if record.get("schemaVersion") != MEASUREMENT_SCHEMA or record.get("sensor") != "AS7341" or record.get("excitationMode") != "CONTINUOUS_UV":
        raise ValueError("Wrong sensor or excitation mode")
    if record.get("opticalProfile") != optical_profile():
        raise ValueError("Incompatible optical profile")
    if any(k in record for k in ("uvOff", "rawUvOff", "fluorescence")):
        raise ValueError("Paired spectra are incompatible")
    on = record["uvOn"]
    if set(on) != set(CHANNELS):
        raise ValueError("Wrong spectral channels")
    for k in CHANNELS:
        if type(on[k]) not in (int, float) or not math.isfinite(on[k]) or not 0 <= on[k] < 65535:
            raise ValueError("Invalid raw spectrum")
    return [on[k] for k in CHANNELS]

class RandomForest:
    def __init__(self, model):
        if (model.get("schema") != MEASUREMENT_SCHEMA or model.get("sensor") != "AS7341"
                or model.get("excitationMode") != "CONTINUOUS_UV"
                or model.get("opticalProfile") != optical_profile()
                or tuple(model.get("features", ())) != FEATURES
                or tuple(model.get("labels", ())) != LABELS):
            raise ValueError("Incompatible forest")
        self.trees = model["trees"]
        self.accepted = model.get("benchValidated") is True
        self.threshold = model.get("minConfidence", 0.8)
        if type(self.threshold) not in (int, float) or not 0.5 <= self.threshold <= 1:
            raise ValueError("Invalid confidence threshold")
        if not 1 <= len(self.trees) <= 32:
            raise ValueError("Invalid tree count")
        for tree in self.trees:
            if not 1 <= len(tree) <= 127:
                raise ValueError("Invalid tree size")
            for i, node in enumerate(tree):
                if len(node) == 3:
                    if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 or x > 1 for x in node):
                        raise ValueError("Invalid leaf")
                    if abs(sum(node) - 1) > 0.001:
                        raise ValueError("Invalid probability sum")
                elif len(node) == 4:
                    f, threshold, left, right = node
                    if (type(f) is not int or not 0 <= f < len(FEATURES)
                            or type(threshold) not in (int, float) or not math.isfinite(threshold)
                            or type(left) is not int or type(right) is not int
                            or not i < left < len(tree) or not i < right < len(tree)):
                        raise ValueError("Invalid tree branch")
                else:
                    raise ValueError("Invalid node")

    def predict(self, record):
        values = vector(record)
        totals = [0.0] * len(LABELS)
        for tree in self.trees:
            node = tree[0]
            while len(node) == 4:
                f, threshold, left, right = node
                node = tree[left if values[f] <= threshold else right]
            for i in range(len(LABELS)):
                totals[i] += node[i]
        best = max(range(len(LABELS)), key=lambda i: totals[i])
        confidence = totals[best] / len(self.trees)
        return LABELS[best], confidence

def load_model(path=MODEL_PATH):
    # MicroPython read(n) allocates n bytes even for a much smaller file.
    # Check the local file size first and parse the stream directly.
    if os.stat(path)[6] > MAX_BYTES:
        raise ValueError("Model too large")
    gc.collect()
    with open(path) as stream:
        return RandomForest(json.load(stream))

def classify(record, model):
    # Only a separately bench-approved model may assign a classification.
    if model is None or not model.accepted:
        return record
    try:
        label, confidence = model.predict(record)
    except (ValueError, KeyError, TypeError):
        record["qualityFlags"].append("MODEL_INPUT_INVALID")
        return record
    flags = record["qualityFlags"]
    if "MODEL_NOT_VALIDATED" in flags:
        flags.remove("MODEL_NOT_VALIDATED")
    if confidence >= model.threshold:
        record["classification"] = label
    else:
        flags.append("LOW_MODEL_CONFIDENCE")
    return record
