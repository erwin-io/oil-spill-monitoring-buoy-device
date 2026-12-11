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
RATIO_FEATURES = FEATURES + tuple("fraction_" + channel for channel in CHANNELS)
MAX_BYTES = 160000
# Measured min/max of the nine original V7 pilot rows (three clean, six oil).
# Only used as conservative provisional coverage for old unapproved exports.
# Never used to auto-label a sample or approve a forest.
PILOT_MIN = [486,77,23,42,22,35,41,17,0.5433467687162624,0.09475807364155168,0.028465346534653466,0.05434782608695652,0.02692778457772338,0.04691689008042895,0.05385556915544676,0.02103960396039604]
PILOT_MAX = [566,94.00001,45,67,52,65,74,56,0.6720297029702971,0.10858585858585859,0.04536290276851913,0.06754032189979514,0.05241935431028877,0.06552419288786096,0.07459677344156479,0.05645161233415714]


def expanded_features(raw):
    total = sum(raw)
    if total <= 0:
        raise ValueError("Empty spectrum")
    return raw + [value / total for value in raw]


def training_support(rows):
    values = [expanded_features(vector(row)) for row in rows]
    if not values:
        raise ValueError("No training records")
    return {"min": [min(col) for col in zip(*values)],
            "max": [max(col) for col in zip(*values)]}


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
                or tuple(model.get("features", ())) not in (FEATURES, RATIO_FEATURES)
                or tuple(model.get("labels", ())) != LABELS):
            raise ValueError("Incompatible forest")
        self.trees = model["trees"]
        self.features = tuple(model["features"])
        self.accepted = model.get("benchValidated") is True
        self.threshold = model.get("minConfidence", 0.8)
        support = model.get("trainingSupport")
        self.legacy_support = support is None
        if support is None:
            if self.accepted:
                raise ValueError("Approved models require measured training support")
            support = {"min": PILOT_MIN, "max": PILOT_MAX}
        self.support_min = support["min"]
        self.support_max = support["max"]
        if len(self.support_min) != len(RATIO_FEATURES) or len(self.support_max) != len(RATIO_FEATURES):
            raise ValueError("Invalid training support dimensions")
        for i, (lo, hi) in enumerate(zip(self.support_min, self.support_max)):
            cap = 65535 if i < len(FEATURES) else 1
            if (type(lo) not in (int, float) or type(hi) not in (int, float)
                    or not math.isfinite(lo) or not math.isfinite(hi)
                    or not 0 <= lo <= hi <= cap):
                raise ValueError("Invalid training support bounds")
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
                    if (type(f) is not int or not 0 <= f < len(self.features)
                            or type(threshold) not in (int, float) or not math.isfinite(threshold)
                            or type(left) is not int or type(right) is not int
                            or not i < left < len(tree) or not i < right < len(tree)):
                        raise ValueError("Invalid tree branch")
                else:
                    raise ValueError("Invalid node")

    def predict(self, record):
        """Raw forest prediction for desktop export parity and diagnostics."""
        raw = vector(record)
        values = expanded_features(raw) if self.features == RATIO_FEATURES else raw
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

    def assess(self, record):
        """Return (usable candidate, score, reason); abstain on novel spectra."""
        try:
            values = expanded_features(vector(record))
            for i, value in enumerate(values):
                lo, hi = self.support_min[i], self.support_max[i]
                # Provisional engineering margin, not a measured detection limit.
                # Scale by observed magnitude; allow a small quantization floor.
                margin = max(2.0 if i < len(FEATURES) else 0.002, 0.1 * hi)
                if value < lo - margin or value > hi + margin:
                    return None, None, "SPECTRUM_OUTSIDE_TRAINING_RANGE"
            label, score = self.predict(record)
            if score < self.threshold:
                return None, score, "LOW_MODEL_CONFIDENCE"
            if label == "INTERFERENCE":
                return None, score, "MODEL_INTERFERENCE"
            return label, score, None
        except (ValueError, KeyError, TypeError, MemoryError):
            return None, None, "MODEL_INPUT_INVALID"

def load_model(path=MODEL_PATH):
    # MicroPython read(n) allocates n bytes even for a much smaller file.
    # Check the local file size first and parse the stream directly.
    if os.stat(path)[6] > MAX_BYTES:
        raise ValueError("Model too large")
    gc.collect()
    with open(path) as stream:
        return RandomForest(json.load(stream))

def classify(record, model, assessment=None):
    """Persist quality gates for all models; only approved ones classify."""
    if model is None:
        return record
    label, score, reason = model.assess(record) if assessment is None else assessment
    flags = record["qualityFlags"]
    if reason and reason not in flags:
        flags.append(reason)
    if model.accepted:
        if "MODEL_NOT_VALIDATED" in flags:
            flags.remove("MODEL_NOT_VALIDATED")
        if label is not None and reason is None:
            record["classification"] = label
    return record
