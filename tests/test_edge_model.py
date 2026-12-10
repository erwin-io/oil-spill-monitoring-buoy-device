import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from drivers.as7341 import CHANNELS
from services.edge_model import RandomForest, FEATURES, LABELS, classify, load_model

def candidate(approved=False):
    return {"schema": 7, "opticalProfile": {"gainCode": 9, "atime": 119, "astep": 599}, "sensor": "AS7341", "excitationMode": "CONTINUOUS_UV", "features": list(FEATURES),
            "labels": list(LABELS), "benchValidated": approved,
            "minConfidence": 0.8, "trees": [[[0, 50, 1, 2], [1, 0, 0], [0, 1, 0]]]}

def sample(value):
    return {"schemaVersion": 7, "opticalProfile": {"gainCode": 9, "atime": 119, "astep": 599}, "sensor": "AS7341", "excitationMode": "CONTINUOUS_UV", "uvOn": {k: value for k in CHANNELS},
            "classification": "INCONCLUSIVE", "qualityFlags": ["FILL_NOT_VERIFIED", "MODEL_NOT_VALIDATED"]}

class EdgeModelTests(unittest.TestCase):
    def test_unapproved_model_and_missing_model_do_not_classify(self):
        for model in (None, RandomForest(candidate())):
            self.assertEqual(classify(sample(80), model)["classification"], "INCONCLUSIVE")

    def test_approved_model_uses_spectral_features(self):
        model = RandomForest(candidate(True))
        self.assertEqual(classify(sample(10), model)["classification"], "NORMAL")
        record = classify(sample(80), model)
        self.assertEqual(record["classification"], "PETROLEUM_OIL")
        self.assertIn("FILL_NOT_VERIFIED", record["qualityFlags"])

    def test_low_confidence(self):
        model = candidate(True)
        model["trees"] = [[[0.5, 0.5, 0]]]
        self.assertEqual(classify(sample(80), RandomForest(model))["classification"], "INCONCLUSIVE")

    def test_invalid_model_rejected(self):
        model = candidate()
        model["trees"][0][0][2] = 0
        with self.assertRaises(ValueError):
            RandomForest(model)

    def test_model_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.json"
            path.write_text(json.dumps(candidate()))
            self.assertFalse(load_model(str(path)).accepted)

    def test_old_pulsed_model_rejected(self):
        model = candidate()
        model["schema"] = 6
        with self.assertRaises(ValueError):
            RandomForest(model)

    def test_old_pulsed_record_rejected(self):
        record = sample(80)
        del record["excitationMode"]
        self.assertEqual(classify(record, RandomForest(candidate(True)))["classification"], "INCONCLUSIVE")
        self.assertIn("MODEL_INPUT_INVALID", record["qualityFlags"])

    def test_previous_as7341_dataset_schema_rejected(self):
        record = sample(80)
        record["schemaVersion"] = 6
        result = classify(record, RandomForest(candidate(True)))
        self.assertEqual(result["classification"], "INCONCLUSIVE")
        self.assertIn("MODEL_INPUT_INVALID", result["qualityFlags"])

    def test_wrong_optical_profile_rejected(self):
        model = candidate(True)
        model["opticalProfile"]["gainCode"] = 4
        with self.assertRaises(ValueError):
            RandomForest(model)
        record = sample(80)
        record["opticalProfile"]["atime"] = 29
        result = classify(record, RandomForest(candidate(True)))
        self.assertEqual(result["classification"], "INCONCLUSIVE")
        self.assertIn("MODEL_INPUT_INVALID", result["qualityFlags"])

    def test_model_loader_does_not_request_maximum_buffer(self):
        data = json.dumps(candidate())
        class HeapLimitedStream(io.StringIO):
            def read(self, size=-1):
                if size > len(data):
                    raise MemoryError("oversized read")
                return super().read(size)
        with patch("services.edge_model.os.stat", return_value=(0,) * 6 + (len(data),)), \
             patch("builtins.open", return_value=HeapLimitedStream(data)):
            self.assertFalse(load_model("model.json").accepted)

    def test_oversized_model_rejected_before_open(self):
        from services.edge_model import MAX_BYTES
        with patch("services.edge_model.os.stat", return_value=(0,) * 6 + (MAX_BYTES + 1,)), \
             patch("builtins.open") as opened:
            with self.assertRaisesRegex(ValueError, "Model too large"):
                load_model("model.json")
            opened.assert_not_called()
