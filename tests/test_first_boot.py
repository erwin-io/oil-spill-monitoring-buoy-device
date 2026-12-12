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
        self.assertNotIn("uvActiveLow", settings)
        self.assertEqual(settings["apPassword"], "12345678")
        self.assertIn("SAFE_SETUP", messages[0])
        self.assertEqual(monitor.ensure_settings(self.path), settings)
        other = monitor.ensure_settings(self.path + ".other")
        self.assertEqual(settings["apPassword"], other["apPassword"])
        self.assertNotEqual(settings["apName"], other["apName"])

    def test_unverified_run_never_initializes_relays(self):
        with patch.object(monitor, "startup_settings", return_value=None), \
             patch.object(monitor, "relay") as relay:
            monitor.run()
            relay.assert_not_called()

    def test_commission_and_preserve_on_restart(self):
        original = monitor.ensure_settings(self.path)
        with contextlib.redirect_stdout(io.StringIO()):
            monitor.commission_hardware(True, self.path)
        saved = monitor.load_settings(self.path)
        self.assertTrue(saved["hardwareVerified"])
        self.assertTrue(saved["pumpActiveLow"])
        self.assertNotIn("uvActiveLow", saved)
        self.assertFalse(saved["uploadEnabled"])
        self.assertEqual(saved["apPassword"], original["apPassword"])
        self.assertEqual(monitor.load_settings(self.path), saved)

    def test_reject_non_boolean_polarity(self):
        with self.assertRaises(ValueError):
            monitor.commission_hardware(1, self.path)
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
        self.assertNotIn("uvActiveLow", migrated)
        self.assertIsNone(migrated["pumpActiveLow"])
        self.assertFalse(migrated["hardwareVerified"])
        self.assertEqual(migrated["apPassword"], settings["apPassword"])
        self.assertEqual(monitor.ensure_settings(self.path), migrated)

    def test_revision_five_requires_recommissioning(self):
        settings = monitor.ensure_settings(self.path)
        settings.update(hardwareRevision=5, hardwareVerified=True,
                        pumpActiveLow=True, uvActiveLow=False, uploadEnabled=True)
        monitor.save_settings(settings, self.path)
        migrated = monitor.ensure_settings(self.path)
        self.assertEqual(migrated["hardwareRevision"], 6)
        self.assertFalse(migrated["hardwareVerified"])
        self.assertFalse(migrated["uploadEnabled"])
        self.assertEqual(migrated["apPassword"], settings["apPassword"])

    def test_v6_optical_migration_preserves_commissioning_and_calibration(self):
        settings = monitor.ensure_settings(self.path)
        settings.update(hardwareRevision=6, hardwareVerified=True, pumpActiveLow=True,
                        measurementSchema=6, bootMode="calibration", uploadEnabled=True)
        monitor.save_settings(settings, self.path)
        migrated = monitor.load_settings(self.path)
        self.assertEqual(migrated["measurementSchema"], 7)
        self.assertEqual(migrated["hardwareRevision"], 6)
        self.assertTrue(migrated["hardwareVerified"])
        self.assertTrue(migrated["pumpActiveLow"])
        self.assertEqual(migrated["bootMode"], "calibration")
        self.assertFalse(migrated["uploadEnabled"])
        self.assertEqual(migrated["apPassword"], settings["apPassword"])
        self.assertEqual(monitor.load_settings(self.path), migrated)

    def test_live_candidate_does_not_upgrade_unvalidated_classification(self):
        from unittest.mock import Mock
        model = Mock(accepted=False)
        model.assess.return_value = ("PETROLEUM_OIL", 0.93, None)
        record = {"classification": "INCONCLUSIVE", "qualityFlags": ["MODEL_NOT_VALIDATED"], "uvOn": {}}
        status = monitor.detection_status(record, model)
        self.assertEqual(status["candidateLabel"], "PETROLEUM_OIL")
        self.assertEqual(status["classification"], "OIL_CHECK_UNVERIFIED")
        self.assertEqual(record["oilSignal"], "OIL_LIKE_SIGNAL")
        self.assertFalse(status["benchValidated"])
        self.assertNotIn("candidateLabel", record)

    def test_readable_live_result_distinguishes_prediction_from_validation(self):
        status = {"classification": "INCONCLUSIVE", "candidateLabel": "PETROLEUM_OIL",
                  "modelScore": .9250541, "benchValidated": False, "uvOn": {"f1": 344},
                  "qualityFlags": ["MODEL_NOT_VALIDATED"], "uploadEnabled": False,
                  "network": {"route": "WIFI", "ap": {"active": False},
                              "sta": {"active": True, "connected": True, "ip": "192.168.1.2"}}}
        out = monitor.format_live_result(status, "sample", True)
        self.assertIn("Experimental oil signal: Oil-like signal", out)
        self.assertIn("Model score: 92.51%", out)
        self.assertIn("Oil check: not verified", out)
        self.assertIn("EXPERIMENTAL MODEL PREDICTION (NOT VALIDATED)", out)
        self.assertIn("STA: ON / CONNECTED", out)
        self.assertIn("Local record: SAVED", out)
        status["candidateLabel"] = "NORMAL"
        self.assertIn("Experimental oil signal: No oil-like signal", monitor.format_live_result(status, "sample", True))
        for label in (None, "INTERFERENCE"):
            status["candidateLabel"] = label
            status["modelScore"] = None
            out = monitor.format_live_result(status, "sample", False)
            self.assertIn("Experimental oil signal: Not available", out)
            self.assertIn("Local record: NOT SAVED", out)

    def test_approved_display_retains_classification(self):
        result = {"candidateLabel": "PETROLEUM_OIL", "modelScore": .7,
                  "benchValidated": True, "classification": "INCONCLUSIVE"}
        out = monitor.format_oil_prediction(result)
        self.assertIn("Experimental oil signal: Oil-like signal", out)
        self.assertIn("Oil check: not verified", out)
        self.assertNotIn("INCONCLUSIVE", out)

    def test_network_runtime_starts_only_once_and_stops_explicitly(self):
        from unittest.mock import Mock
        clock = Mock()
        settings = {"uploadEnabled": False}
        with patch.object(monitor, "MeasurementQueue") as queue, \
             patch("_thread.start_new_thread") as start, \
             patch("services.uplink.WifiSetup", side_effect=AssertionError("Boot must not initialize radio synchronously")) as setup:
            runtime = monitor.NetworkRuntime(settings, clock)
            runtime.start()
            runtime.start()
            self.assertEqual(start.call_count, 2)
            setup.assert_not_called()
            portal_args = start.call_args_list[0].args[1]
            args = start.call_args_list[1].args[1]
            self.assertIs(portal_args[4], args[5])
            self.assertFalse(portal_args[2]())
            self.assertIs(args[1], runtime.queue)
            self.assertFalse(args[3]())
            args[4]({"route": "WIFI"})
            self.assertEqual(runtime.status["route"], "WIFI")
            runtime.stop()
            self.assertTrue(args[3]())
            runtime.start()
            self.assertEqual(start.call_count, 2)
            self.assertTrue(portal_args[2]())
            queue.assert_called_once()

    def test_menu_autonomous_reuses_network_worker(self):
        from unittest.mock import Mock
        import sys
        import main
        settings = {"pumpActiveLow": True}
        network = Mock()
        pump = Mock()
        machine = Mock()
        def visit_menu(factory, relay, autonomous):
            network.start.assert_called_once()
            autonomous()
            autonomous()
            network.stop.assert_not_called()
        with patch.dict(sys.modules, {"machine": machine}), \
             patch.object(monitor, "startup_settings", return_value=settings), \
             patch.object(monitor, "relay", return_value=pump), \
             patch.object(monitor, "NetworkRuntime", return_value=network), \
             patch.object(monitor, "run") as run, \
             patch("app.terminal.menu", side_effect=visit_menu):
            main.run_terminal()
        run.assert_not_called()
        network.stop.assert_called_once()

    def test_readable_novel_spectrum_is_unknown_not_oil_or_clean(self):
        status = {"candidateLabel": None, "modelScore": None,
                  "benchValidated": False, "predictionReason": "SPECTRUM_OUTSIDE_TRAINING_RANGE"}
        result = monitor.format_oil_prediction(status)
        self.assertIn("Experimental oil signal: Not available", result)
        self.assertIn("Reason: SPECTRUM_OUTSIDE_TRAINING_RANGE", result)

    def test_rejected_binary_prediction_visible_but_never_classified(self):
        from unittest.mock import Mock
        for label, display in (("NORMAL", "No oil-like signal"), ("PETROLEUM_OIL", "Oil-like signal")):
            for reason in ("SPECTRUM_OUTSIDE_TRAINING_RANGE", "LOW_MODEL_CONFIDENCE"):
                model = Mock(accepted=True)
                model.assess.return_value = (None, None, reason)
                model.predict.return_value = (label, .51)
                record = {"classification": "INCONCLUSIVE", "qualityFlags": [], "uvOn": {}}
                result = monitor.detection_status(record, model)
                out = monitor.format_oil_prediction(result)
                self.assertIn("Experimental oil signal: " + display, out)
                self.assertIn("Model score: 51.00%", out)
                self.assertIn("Reliability: REJECTED", out)
                self.assertIn(reason, record["qualityFlags"])
                self.assertEqual(record["classification"], "OIL_CHECK_RETEST")
                self.assertIn("Oil check: retest needed", out)
                self.assertIn(record["oilSignal"], ("OIL_LIKE_SIGNAL", "NO_OIL_LIKE_SIGNAL"))
                self.assertNotIn("candidateLabel", record)

    def test_missing_invalid_and_interference_do_not_fabricate_binary_prediction(self):
        from unittest.mock import Mock
        for reason in ("MODEL_INPUT_INVALID", "MODEL_INTERFERENCE"):
            model = Mock(accepted=False)
            model.assess.return_value = (None, None, reason)
            record = {"classification": "INCONCLUSIVE", "qualityFlags": [], "uvOn": {}}
            status = monitor.detection_status(record, model)
            model.predict.assert_not_called()
            self.assertIn("Experimental oil signal: Not available", monitor.format_oil_prediction(status))

    def test_pump_timer_cuts_power_and_latches(self):
        from unittest.mock import Mock
        pin, timer = Mock(), Mock()
        pump = monitor.PumpDeadline(pin, 1, timer, 0)
        pump(True)
        timer.init.assert_called_once_with(period=62000, mode=0, callback=pump.expire)
        pin.value.assert_called_with(0)
        pump.expire(timer)
        pin.value.assert_called_with(1)
        pump(False)
        with self.assertRaises(RuntimeError):
            pump(True)
        pin.value.assert_called_with(1)

    def test_timer_arm_failure_never_energizes_pump(self):
        from unittest.mock import Mock
        pin, timer = Mock(), Mock()
        timer.init.side_effect = OSError("timer failed")
        pump = monitor.PumpDeadline(pin, 1, timer, 0)
        with self.assertRaises(OSError):
            pump(True)
        self.assertTrue(all(c.args == (1,) for c in pin.value.call_args_list))

    def test_publish_result_before_storage_and_report_failure(self):
        from unittest.mock import Mock
        messages = []
        queue = Mock()
        def save(record):
            self.assertIn("Experimental oil signal: Oil-like signal", messages[0])
            self.assertIn("Local record: PENDING", messages[0])
            raise OSError("full")
        queue.save.side_effect = save
        result = {"candidateLabel": "PETROLEUM_OIL", "modelScore": .9}
        self.assertFalse(monitor.publish_live_result(result, {"measurementId": "x"}, queue, messages.append))
        self.assertIn("Local record: NOT SAVED", messages[-1])


    def test_early_wifi_reservation_constructs_both_without_activation(self):
        import main
        import sys
        from unittest.mock import Mock, call
        fake = Mock()
        fake.AP_IF, fake.STA_IF = 1, 0
        ap, sta = Mock(), Mock()
        fake.WLAN.side_effect = [ap, sta]
        with patch.dict(sys.modules, {"network": fake}), patch("builtins.print"):
            self.assertTrue(main.reserve_native_wifi())
        self.assertEqual(fake.WLAN.call_args_list, [call(1), call(0)])
        ap.active.assert_not_called()
        sta.active.assert_not_called()
        sta.connect.assert_not_called()

    def test_native_wifi_oom_has_explicit_diagnostic(self):
        import main
        import sys
        from unittest.mock import Mock
        fake = Mock()
        fake.WLAN.side_effect = OSError("WiFi Out of Memory")
        with patch.dict(sys.modules, {"network": fake}), patch("builtins.print") as output:
            self.assertFalse(main.reserve_native_wifi())
        self.assertIn("WiFi Out of Memory", str(output.call_args_list))

    def test_device_reserves_wifi_before_loading_settings_even_on_failure(self):
        import main
        order = []
        def reserve():
            order.append("wifi")
            return False
        def settings():
            order.append("settings")
            return None
        with patch.object(main, "reserve_native_wifi", side_effect=reserve), \
             patch.object(monitor, "startup_settings", side_effect=settings), \
             patch("builtins.print"):
            main.run_device()
        self.assertEqual(order, ["wifi", "settings"])

    def test_timestamp_requires_verified_sync(self):
        from unittest.mock import patch
        from app.monitor import timestamp
        with patch("app.monitor.time.gmtime", return_value=(2026,12,13,1,2,3,0,0)):
            self.assertIsNone(timestamp())
            self.assertIsNone(timestamp(False))
            self.assertEqual(timestamp(True),"2026-12-13T01:02:03Z")
