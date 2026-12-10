"""Train on real, labeled AS7341 JSONL records on a desktop, never the ESP32.

Each line contains sensor, excitationMode, uvOn, sampleGroup and label. Group by
independent water preparation/trial, not by cycles of the same sample.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.edge_model import FEATURES, LABELS, MAX_BYTES, RandomForest, vector
from config import MEASUREMENT_SCHEMA, optical_profile

def main():
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.model_selection import GroupShuffleSplit
    from sklearn.metrics import classification_report, confusion_matrix
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dataset", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    rows = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    x, y, groups = [], [], []
    for row in rows:
        if row.get("label") not in LABELS or not isinstance(row.get("sampleGroup"), str) or not row["sampleGroup"].strip():
            raise ValueError("Every record needs a ground-truth label and independent sampleGroup")
        x.append(vector(row))
        y.append(row["label"])
        groups.append(row["sampleGroup"])
    split = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=42)
    train, test = next(split.split(x, y, groups))
    if set(y[i] for i in train) != set(LABELS) or set(y[i] for i in test) != set(LABELS):
        raise ValueError("Collect additional independent samples for all three classes in both splits")
    forest = RandomForestClassifier(n_estimators=24, max_depth=6, min_samples_leaf=2,
                                    class_weight="balanced", random_state=42, n_jobs=-1)
    forest.fit([x[i] for i in train], [y[i] for i in train])
    predictions = forest.predict([x[i] for i in test])
    print(classification_report([y[i] for i in test], predictions, labels=LABELS, zero_division=0))
    print("Confusion matrix (label order):", LABELS)
    print(confusion_matrix([y[i] for i in test], predictions, labels=LABELS))
    trees = []
    for estimator in forest.estimators_:
        tree = estimator.tree_
        nodes = []
        for i in range(tree.node_count):
            left, right = int(tree.children_left[i]), int(tree.children_right[i])
            if left == right:
                values = tree.value[i][0]
                total = float(sum(values))
                nodes.append([float(values[list(forest.classes_).index(label)]) / total for label in LABELS])
            else:
                nodes.append([int(tree.feature[i]), float(tree.threshold[i]), left, right])
        trees.append(nodes)
    model = {"schema": MEASUREMENT_SCHEMA, "opticalProfile": optical_profile(), "sensor": "AS7341", "excitationMode": "CONTINUOUS_UV",
             "features": list(FEATURES),
             "labels": list(LABELS), "trees": trees, "minConfidence": 0.8,
             "benchValidated": False}
    candidate = RandomForest(model)
    for i in test:
        label, _ = candidate.predict(rows[i])
        if label != forest.predict([x[i]])[0]:
            # Ties can differ by class ordering; flag rather than silently deploy.
            raise ValueError("Export prediction mismatch on held-out data")
    data = json.dumps(model, separators=(",", ":"))
    if len(data) > MAX_BYTES:
        raise ValueError("Export exceeds device model size limit")
    args.output.write_text(data, encoding="utf-8")
    print("Candidate saved; benchValidated remains false. Review independent bench evidence before activation.")

if __name__ == "__main__":
    main()
