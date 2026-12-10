import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from app import monitor


class FirstBootTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "settings.json")

    def test_first_boot_creates_safe_configuration(self):
        messages = []
        self.assertIsNone(monitor.startup_settings(self.path, messages.append))
        settings = monitor.ensure_settings(self.path)
        self.assertFalse(settings["hardwareVerified"])
        self.assertFalse(settings["uploadEnabled"])
        self.assertIsNone(settings["pumpActiveLow"])
        self.assertIsNone(settings["uvActiveLow"])
        self.assertGreaterEqual(len(settings["apPassword"]), 12)
        self.assertIn("SAFE_SETUP", messages[0])
        self.assertEqual(monitor.ensure_settings(self.path), settings)
        other = monitor.ensure_settings(self.path + ".other")
        self.assertNotEqual(settings["apPassword"], other["apPassword"])

    def test_unverified_run_never_initializes_relays(self):
        with patch.object(monitor, "startup_settings", return_value=None), \
             patch.object(monitor, "relay") as relay:
            monitor.run()
            relay.assert_not_called()

    def test_commission_and_preserve_on_restart(self):
        original = monitor.ensure_settings(self.path)
        with contextlib.redirect_stdout(io.StringIO()):
            monitor.commission_hardware(True, False, self.path)
        saved = monitor.load_settings(self.path)
        self.assertTrue(saved["hardwareVerified"])
        self.assertTrue(saved["pumpActiveLow"])
        self.assertFalse(saved["uvActiveLow"])
        self.assertFalse(saved["uploadEnabled"])
        self.assertEqual(saved["apPassword"], original["apPassword"])
        self.assertEqual(monitor.load_settings(self.path), saved)

    def test_reject_non_boolean_polarity(self):
        with self.assertRaises(ValueError):
            monitor.commission_hardware(1, False, self.path)
        self.assertFalse(os.path.exists(self.path))

    def test_bad_json_is_not_overwritten(self):
        with open(self.path, "w") as stream:
            stream.write("broken")
        self.assertIsNone(monitor.startup_settings(self.path, lambda _: None))
        with open(self.path) as stream:
            self.assertEqual(stream.read(), "broken")

    def test_non_missing_io_error_is_not_overwritten(self):
        with patch("builtins.open", side_effect=OSError(13, "denied")), \
             patch.object(monitor, "save_settings") as save:
            self.assertIsNone(monitor.startup_settings(self.path, lambda _: None))
            save.assert_not_called()

    def test_legacy_settings_migrate_without_losing_credentials(self):
        settings = monitor.ensure_settings(self.path)
        settings.pop("hardwareRevision")
        settings.update(hardwareVerified=True, pumpActiveLow=False, uvActiveLow=True)
        monitor.save_settings(settings, self.path)
        migrated = monitor.ensure_settings(self.path)
        self.assertIsNone(migrated["uvActiveLow"])
        self.assertIsNone(migrated["pumpActiveLow"])
        self.assertFalse(migrated["hardwareVerified"])
        self.assertEqual(migrated["apPassword"], settings["apPassword"])
        self.assertEqual(monitor.ensure_settings(self.path), migrated)

    def test_revision_four_requires_recommissioning(self):
        settings = monitor.ensure_settings(self.path)
        settings.update(hardwareRevision=4, hardwareVerified=True,
                        pumpActiveLow=True, uvActiveLow=False, uploadEnabled=True)
        monitor.save_settings(settings, self.path)
        migrated = monitor.ensure_settings(self.path)
        self.assertEqual(migrated["hardwareRevision"], 5)
        self.assertFalse(migrated["hardwareVerified"])
        self.assertFalse(migrated["uploadEnabled"])
        self.assertEqual(migrated["apPassword"], settings["apPassword"])
