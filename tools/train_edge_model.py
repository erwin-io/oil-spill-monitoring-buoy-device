"""Train a real-data Random Forest with raw counts and normalized fractions.
Independent sample preparations, not technical repeats, are split by label.
Both NORMAL and PETROLEUM_OIL are required; INTERFERENCE is optional.
"""
import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.edge_model import (RATIO_FEATURES, LABELS, MAX_BYTES, RandomForest,
                                 vector, expanded_features, training_support)
from config import MEASUREMENT_SCHEMA, optical_profile


def split_groups(rows):
    by_label = {}
    group_labels = {}
    for row in rows:
        label, group = row.get("label"), row.get("sampleGroup")
        if label not in LABELS or not isinstance(group, str) or not group.strip():
            raise ValueError("Every record needs a ground-truth label and independent sampleGroup")
        if group in group_labels and group_labels[group] != label:
            raise ValueError("Conflicting labels for sampleGroup: " + group)
        group_labels[group] = label
        by_label.setdefault(label, set()).add(group)
    if not {"NORMAL", "PETROLEUM_OIL"}.issubset(by_label):
        raise ValueError("Collect both clean water and known petroleum samples")
    rng = random.Random(42)
    held_out = set()
    for label, groups in sorted(by_label.items()):
        if len(groups) < 2:
            raise ValueError("Need at least two independent preparations for " + label +
                             "; three or more per water/oil type recommended")
        ordered = sorted(groups)
        rng.shuffle(ordered)
        held_out.update(ordered[:max(1, len(ordered) // 4)])
    train = [i for i, row in enumerate(rows) if row["sampleGroup"] not in held_out]
    test = [i for i, row in enumerate(rows) if row["sampleGroup"] in held_out]
    return train, test


def main():
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import classification_report, confusion_matrix
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dataset", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    rows = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    train, test = split_groups(rows)
    x = [expanded_features(vector(row)) for row in rows]
    y = [row["label"] for row in rows]
    forest = RandomForestClassifier(n_estimators=24, max_depth=6, min_samples_leaf=2,
                                    class_weight="balanced", random_state=42, n_jobs=-1)
    forest.fit([x[i] for i in train], [y[i] for i in train])
    predictions = forest.predict([x[i] for i in test])
    print("Raw forest held-out results:")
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
                classes = list(forest.classes_)
                nodes.append([float(values[classes.index(label)]) / total if label in classes else 0.0
                              for label in LABELS])
            else:
                nodes.append([int(tree.feature[i]), float(tree.threshold[i]), left, right])
        trees.append(nodes)
    model = {"schema": MEASUREMENT_SCHEMA, "opticalProfile": optical_profile(),
             "sensor": "AS7341", "excitationMode": "CONTINUOUS_UV",
             "features": list(RATIO_FEATURES), "labels": list(LABELS),
             "trees": trees, "minConfidence": 0.8, "benchValidated": False,
             "trainingSupport": training_support([rows[i] for i in train])}
    candidate = RandomForest(model)
    outcomes = {label: {"correct": 0, "wrong": 0, "unknown": 0} for label in LABELS}
    for i in test:
        label, _ = candidate.predict(rows[i])
        if label != forest.predict([x[i]])[0]:
            raise ValueError("Export prediction mismatch on held-out data")
        usable, _, reason = candidate.assess(rows[i])
        outcome = "unknown" if usable is None else ("correct" if usable == y[i] else "wrong")
        outcomes[y[i]][outcome] += 1
    print("Guarded held-out results (UNKNOWN is an abstention, not a correct prediction):")
    print(json.dumps(outcomes, indent=2))
    data = json.dumps(model, separators=(",", ":"))
    if len(data.encode()) > MAX_BYTES:
        raise ValueError("Export exceeds device model size limit")
    args.output.write_text(data, encoding="utf-8")
    print("Candidate saved; benchValidated remains false. Independent validation is required.")

if __name__ == "__main__":
    main()
