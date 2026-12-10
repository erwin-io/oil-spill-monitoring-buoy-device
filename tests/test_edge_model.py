import json
import tempfile
import unittest
from pathlib import Path
from drivers.as7341 import CHANNELS
from services.edge_model import RandomForest, FEATURES, LABELS, classify, load_model

def candidate(approved=False):
    return {"schema": 5, "sensor": "AS7341", "excitationMode": "PAIRED_UV", "features": list(FEATURES),
            "labels": list(LABELS), "benchValidated": approved,
            "minConfidence": 0.8, "trees": [[[0, 50, 1, 2], [1, 0, 0], [0, 1, 0]]]}

def sample(value):
    return {"schemaVersion": 5, "sensor": "AS7341", "excitationMode": "PAIRED_UV", "uvOn": {k: value for k in CHANNELS}, "uvOff": {k: 0 for k in CHANNELS}, "fluorescence": {k: value for k in CHANNELS},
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
        model["schema"] = 4
        with self.assertRaises(ValueError):
            RandomForest(model)

    def test_old_pulsed_record_rejected(self):
        record = sample(80)
        del record["excitationMode"]
        self.assertEqual(classify(record, RandomForest(candidate(True)))["classification"], "INCONCLUSIVE")
        self.assertIn("MODEL_INPUT_INVALID", record["qualityFlags"])

    def test_previous_as7341_dataset_schema_rejected(self):
        record = sample(80)
        record["schemaVersion"] = 3
        result = classify(record, RandomForest(candidate(True)))
        self.assertEqual(result["classification"], "INCONCLUSIVE")
        self.assertIn("MODEL_INPUT_INVALID", result["qualityFlags"])
