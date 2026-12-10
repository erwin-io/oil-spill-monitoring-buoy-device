"""Bounded persistent flash queue. Only confirmed server acceptance removes a record."""
import json
import os

class MeasurementQueue:
    def __init__(self, folder="/measurements-v4", limit=256):
        self.folder, self.limit = folder, limit
        try:
            os.mkdir(folder)
        except OSError:
            os.listdir(folder)

    def names(self):
        return sorted(n for n in os.listdir(self.folder) if n.endswith(".json"))

    def save(self, record):
        if len(self.names()) >= self.limit:
            raise OSError("Measurement queue full")
        path = self.folder + "/" + record["measurementId"] + ".json"
        tmp = path + ".tmp"
        with open(tmp, "w") as stream:
            json.dump(record, stream)
        os.rename(tmp, path)
        if hasattr(os, "sync"):
            os.sync()

    def peek(self):
        names = self.names()
        if not names:
            return None
        path = self.folder + "/" + names[0]
        with open(path) as stream:
            return path, json.load(stream)

    def acknowledge(self, path):
        os.remove(path)
