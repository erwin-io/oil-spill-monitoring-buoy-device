"""Bounded persistent flash queue. Only confirmed server acceptance removes a record."""
import json
import os

class MeasurementQueue:
    def __init__(self, folder="/measurements-v7", limit=256):
        self.folder, self.limit = folder, limit
        self.deferred = set()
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
        # Rotate only explicitly rejected records; preserve every file.
        candidates = [n for n in names if n not in self.deferred]
        if not candidates:
            self.deferred.clear()
            candidates = names
        path = self.folder + "/" + candidates[0]
        with open(path) as stream:
            record = json.load(stream)
        # The original record remains byte-for-byte unchanged. Persisted
        # marker makes the corrected payload stable across resets/retries.
        try:
            os.stat(path + ".unknown-time")
        except OSError as exc:
            if not exc.args or exc.args[0] != 2:
                raise
        else:
            record["measuredAt"] = None
        return path, record

    def mark_time_unknown(self, path):
        marker = path + ".unknown-time"
        with open(marker + ".tmp", "w") as stream:
            stream.write("TIMESTAMP_OUT_OF_RANGE\n")
        if hasattr(os, "replace"):
            os.replace(marker + ".tmp", marker)
        else:
            os.rename(marker + ".tmp", marker)
        if hasattr(os, "sync"):
            os.sync()

    def defer(self, path):
        self.deferred.add(path.rsplit('/',1)[-1])

    def acknowledge(self, path):
        os.remove(path)
        try:
            os.remove(path + ".unknown-time")
        except OSError as exc:
            if not exc.args or exc.args[0] != 2:
                print("Queue marker cleanup failed; accepted measurement removed")
        self.deferred.discard(path.rsplit('/',1)[-1])
