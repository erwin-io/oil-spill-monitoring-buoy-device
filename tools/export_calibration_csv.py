"""Export canonical JSONL records to a human-readable CSV, preserving raw spectra."""
import argparse
import csv
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drivers.as7341 import CHANNELS
from services.edge_model import vector

def export(source, destination):
    fields = ["sampleGroup", "label", "waterType", "oilType", "concentrationNote",
              "sampleNumber", "repeatCount", "schemaVersion"]
    spectral = [prefix + "_" + k for prefix in ("uvOn",) for k in CHANNELS]
    with destination.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=fields + ["gainCode", "atime", "astep"] + spectral + ["rawUvOn"])
        writer.writeheader()
        with source.open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                record = json.loads(line)
                vector(record)
                row = {k: record.get(k, "") for k in fields}
                # Protect text cells from spreadsheet formula execution.
                for k in fields:
                    if isinstance(row[k], str) and row[k].startswith(("=", "+", "-", "@", "\t", "\r")):
                        row[k] = "'" + row[k]
                for prefix in ("uvOn",):
                    for k in CHANNELS:
                        row[prefix + "_" + k] = record[prefix][k]
                for k in ("rawUvOn",):
                    row[k] = json.dumps(record.get(k, []))
                row.update(record["opticalProfile"])
                writer.writerow(row)

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("destination", type=Path)
    a = p.parse_args()
    if a.source.resolve() == a.destination.resolve():
        p.error("Source and destination must differ")
    export(a.source, a.destination)
