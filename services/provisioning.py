"""Offline factory APN and label storage; no ownership or upload credential."""
import json

SETUP_FILE = "/blueguard-setup.json"

def _is_missing(exc):
    """MicroPython OSError often exposes errno in args[0], not .errno."""
    code = getattr(exc, "errno", None)
    if code is None:
        args = getattr(exc, "args", ())
        code = args[0] if args else None
    return code == 2



def validate_settings(data):
    if not isinstance(data, dict) or set(data) != {"label", "apn"}:
        raise ValueError("Unexpected setup fields")
    label, apn = data["label"], data["apn"]
    if not isinstance(label, str) or not 1 <= len(label) <= 30:
        raise ValueError("Invalid device label length")
    if not isinstance(apn, str) or not 1 <= len(apn) <= 64:
        raise ValueError("Invalid APN length")
    if any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-" for c in label):
        raise ValueError("Invalid label characters")
    if any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_" for c in apn):
        raise ValueError("Invalid APN characters")
    return {"label": label, "apn": apn}


class ProvisioningStore:
    def __init__(self, path=SETUP_FILE):
        self.path = path

    def load(self):
        try:
            with open(self.path, "r") as f:
                record = json.load(f)
        except OSError as exc:
            if _is_missing(exc):
                return None
            raise
        if not isinstance(record, dict) or record.get("schema") != 1:
            raise ValueError("Corrupted provisioning record")
        return validate_settings(record.get("settings"))


