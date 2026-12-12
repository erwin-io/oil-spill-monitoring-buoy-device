import unittest
from services.uplink import upload_one, PATH

class Queue:
    def __init__(self):
        self.record = ("sample.json", {"measurementId": "sample"})
        self.acked = []
    def peek(self):
        return self.record
    def acknowledge(self, path):
        self.acked.append(path)

class Transport:
    def __init__(self, status):
        self.status = status
    def request(self, method, path, headers, record):
        assert method == "POST" and path == PATH
        assert headers["X-Device-ID"] == "test"
        return {"status": self.status}

class UplinkTests(unittest.TestCase):
    def test_only_success_acknowledges(self):
        for status in (200, 201, 400, 401, 429, 503):
            queue = Queue()
            self.assertEqual(upload_one(queue, {"deviceId": "test", "deviceKey": "test"}, Transport(status)), status)
            self.assertEqual(bool(queue.acked), status in (200, 201))

    def test_empty_queue(self):
        queue = Queue()
        queue.record = None
        self.assertIsNone(upload_one(queue, {}, None))

    def test_network_status_reports_actual_interfaces(self):
        from services.uplink import network_status
        from unittest.mock import Mock
        wifi = Mock()
        wifi.name = "BlueGuard-test"
        wifi.ap.active.return_value = True
        wifi.ap.ifconfig.return_value = ("192.168.4.1",)
        wifi.sta.active.return_value = True
        wifi.sta.isconnected.return_value = False
        status = network_status(wifi, phase="STA_CONNECTING")
        self.assertEqual(status["ap"]["ip"], "192.168.4.1")
        self.assertTrue(status["ap"]["portalReady"])
        self.assertFalse(status["sta"]["connected"])
        self.assertIsNone(status["sta"]["ip"])
        wifi.ap.active.return_value = False
        wifi.sta.isconnected.return_value = True
        wifi.sta.ifconfig.return_value = ("192.168.1.20",)
        status = network_status(wifi, "WIFI", "LINK_UP")
        self.assertFalse(status["ap"]["active"])
        self.assertFalse(status["ap"]["portalReady"])
        self.assertEqual(status["sta"]["ip"], "192.168.1.20")
        self.assertNotIn("password", str(status))

    def test_network_status_unknown_without_interfaces(self):
        from services.uplink import network_status
        status = network_status(None, phase="WIFI_INIT_FAILED")
        self.assertIsNone(status["ap"]["active"])
        self.assertIsNone(status["sta"]["connected"])

    def test_uplink_uses_sta_without_owning_portal(self):
        from services.uplink import worker, PortalState
        from unittest.mock import Mock, patch
        class Clock:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self, a, b): return a - b
            def sleep_ms(self, ms): self.now += ms
        clock = Clock()
        portal = PortalState()
        wifi = portal.wifi = Mock()
        wifi.name = "BlueGuard-test"
        wifi.ap.active.return_value = True
        wifi.sta.active.return_value = True
        wifi.sta.isconnected.return_value = True
        wifi.ap.ifconfig.return_value = ("192.168.4.1",)
        wifi.sta.ifconfig.return_value = ("192.168.1.20",)
        queue = Queue()
        queue.record = None
        snapshots = []
        with patch("services.uplink.load_connectivity_mode", return_value="WIFI"), \
             patch("services.uplink.open_board_cellular", side_effect=AssertionError("must not dial LTE")), \
             patch("services.uplink.load_wifi", return_value=("test", "secret123")), \
             patch("services.uplink.create_verified_transport") as tls, \
             patch("builtins.print"):
            worker(clock, queue, {"apName": "test", "apPassword": "secret123",
                                  "apn": "internet", "uploadEnabled": True},
                   lambda: clock.now >= 10000, snapshots.append, portal)
        wifi.poll.assert_not_called()
        wifi.open.assert_not_called()
        wifi.close.assert_not_called()
        wifi.sta.disconnect.assert_not_called()
        tls.assert_not_called()
        self.assertTrue(any(s["route"] == "WIFI" for s in snapshots))

    def test_sta_revision_reconnects_and_tls_failure_backs_off(self):
        from services.uplink import worker, PortalState
        from unittest.mock import Mock, patch
        portal = PortalState()
        wifi = portal.wifi = Mock()
        wifi.name = "BlueGuard-test"
        wifi.ap.active.return_value = True
        wifi.sta.active.return_value = True
        wifi.sta.isconnected.return_value = True
        wifi.ap.ifconfig.return_value = ("192.168.4.1",)
        wifi.sta.ifconfig.return_value = ("192.168.1.20",)
        class Clock:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self, a, b): return a - b
            def sleep_ms(self, ms):
                self.now += ms
                if self.now >= 1000:
                    portal.revision = 1
        clock = Clock()
        with patch("services.uplink.load_connectivity_mode", return_value="WIFI"), \
             patch("services.uplink.open_board_cellular", side_effect=AssertionError("must not dial LTE")), \
             patch("services.uplink.load_wifi", return_value=("test", "secret123")), \
             patch("services.uplink.load_identity", return_value={"deviceId":"x","deviceKey":"y"}), \
             patch("services.uplink.load_cloud_profile", return_value={}), \
             patch("services.uplink.create_verified_transport", side_effect=OSError(5)) as tls, \
             patch("builtins.print"):
            worker(clock, Queue(), {"apn": "internet", "uploadEnabled": True},
                   lambda: clock.now >= 12000, None, portal)
        wifi.sta.connect.assert_called_once_with("test", "secret123")
        self.assertEqual(tls.call_count, 2)
        wifi.close.assert_not_called()

    def test_listener_bind_failure_keeps_protected_ap_active_and_retries(self):
        from services.wifi_setup import WifiSetup
        from unittest.mock import Mock, patch
        wifi = WifiSetup.__new__(WifiSetup)
        wifi.name, wifi.password = "BlueGuard-test", "secret123"
        wifi.ap = Mock()
        active = [False]
        def set_active(value=None):
            if value is not None:
                active[0] = value
            return active[0]
        wifi.ap.active.side_effect = set_active
        wifi.ap.ifconfig.return_value = ("192.168.4.1",)
        wifi.server, wifi.server_ip, wifi.ap_configured = None, None, False
        bad, good, restored = Mock(), Mock(), Mock()
        bad.bind.side_effect = OSError(98)
        with patch("socket.socket", side_effect=[bad, good, restored]):
            with self.assertRaises(OSError):
                wifi.open()
            self.assertTrue(active[0])
            self.assertTrue(wifi.ap_configured)
            self.assertIsNone(wifi.server)
            bad.close.assert_called_once()
            wifi.open()
            self.assertIs(wifi.server, good)
            wifi.ap.config.assert_called_once()
            wifi.open()
            wifi.ap.config.assert_called_once()
            active[0] = False
            wifi.open()
            good.close.assert_called_once()
            self.assertIs(wifi.server, restored)
            self.assertTrue(active[0])
            wifi.close()
            self.assertFalse(active[0])

    def test_ap_configuration_failure_disables_unverified_ap(self):
        from services.wifi_setup import WifiSetup
        from unittest.mock import Mock
        wifi = WifiSetup.__new__(WifiSetup)
        wifi.name, wifi.password = "BlueGuard-test", "secret123"
        wifi.ap = Mock()
        wifi.ap.config.side_effect = OSError(5)
        wifi.server, wifi.server_ip, wifi.ap_configured = None, None, False
        with self.assertRaises(OSError):
            wifi.open()
        wifi.ap.active.assert_called_with(False)
        self.assertFalse(wifi.ap_configured)

    def test_portal_accept_timeout_vs_broken_listener(self):
        from services.wifi_setup import WifiSetup
        from unittest.mock import Mock
        wifi = WifiSetup.__new__(WifiSetup)
        wifi.server = Mock()
        wifi.server.accept.side_effect = OSError(110)
        self.assertFalse(wifi.poll())
        wifi.server.accept.side_effect = OSError("timed out")
        self.assertFalse(wifi.poll())
        wifi.server.accept.side_effect = OSError(9)
        with self.assertRaises(OSError):
            wifi.poll()

    def test_portal_worker_recovers_listener_without_touching_cloud(self):
        from services.uplink import portal_worker, PortalState
        from unittest.mock import Mock, patch
        class Clock:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self, a, b): return a - b
            def sleep_ms(self, ms): self.now += ms
        clock = Clock()
        wifi = Mock()
        wifi.name = "BlueGuard-test"
        wifi.ap_configured = True
        wifi.poll.side_effect = [OSError(9), True, False]
        portal = PortalState()
        with patch("services.uplink.WifiSetup", return_value=wifi), \
             patch("services.uplink.open_board_cellular") as lte, \
             patch("services.uplink.create_verified_transport") as tls, \
             patch("builtins.print"):
            portal_worker(clock, {"apName": "BlueGuard-test", "apPassword": "secret123"},
                          lambda: clock.now >= 1040, None, portal)
        self.assertIs(portal.wifi, wifi)
        self.assertEqual(portal.revision, 1)
        wifi.close_listener.assert_called_once()
        self.assertEqual(wifi.open.call_count, 3)
        wifi.close.assert_called_once()
        lte.assert_not_called()
        tls.assert_not_called()


    def test_ap_serves_while_cloud_transport_is_blocked(self):
        import threading
        from app.runtime import SystemClock
        from services.uplink import worker, portal_worker, PortalState
        from unittest.mock import Mock, patch
        clock = SystemClock()
        portal = PortalState()
        wifi = Mock()
        wifi.name = "BlueGuard-test"
        wifi.ap.active.return_value = True
        wifi.sta.active.return_value = True
        wifi.sta.isconnected.return_value = True
        wifi.ap.ifconfig.return_value = ("192.168.4.1",)
        wifi.sta.ifconfig.return_value = ("192.168.1.20",)
        stop = threading.Event()
        uploading = threading.Event()
        served = threading.Event()
        release = threading.Event()
        failures = []
        queue = Queue()
        settings = {"apName": "BlueGuard-test", "apPassword": "secret123",
                    "apn": "internet", "uploadEnabled": True}
        def poll():
            if uploading.is_set() and not release.is_set():
                served.set()
            return False
        wifi.poll.side_effect = poll
        def blocked_request(*args):
            uploading.set()
            if not release.wait(3):
                raise RuntimeError("Test release timed out")
            return {"status": 201}
        transport = Mock()
        transport.request.side_effect = blocked_request
        def guarded(target, args):
            try:
                target(*args)
            except BaseException as exc:
                failures.append(exc)
        ap = threading.Thread(target=guarded, args=(portal_worker,
            (clock, settings, stop.is_set, None, portal)), daemon=True)
        cloud = threading.Thread(target=guarded, args=(worker,
            (clock, queue, settings, stop.is_set, None, portal)), daemon=True)
        with patch("services.uplink.WifiSetup", return_value=wifi), \
             patch("services.uplink.load_connectivity_mode", return_value="WIFI"), \
             patch("services.uplink.open_board_cellular", side_effect=AssertionError("must not dial LTE")), \
             patch("services.uplink.load_wifi", return_value=("test", "secret123")), \
             patch("services.uplink.load_identity", return_value={"deviceId": "x", "deviceKey": "y"}), \
             patch("services.uplink.load_cloud_profile", return_value={}), \
             patch("services.uplink.create_verified_transport", return_value=transport), \
             patch("builtins.print"):
            ap.start()
            cloud.start()
            try:
                self.assertTrue(uploading.wait(2), "Cloud did not enter transport")
                self.assertTrue(served.wait(2), "AP did not poll during blocked cloud request")
                self.assertEqual(queue.acked, [])
            finally:
                stop.set()
                release.set()
                ap.join(3)
                cloud.join(3)
        self.assertFalse(ap.is_alive())
        self.assertFalse(cloud.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(queue.acked, ["sample.json"])

    def test_ap_setup_failure_still_publishes_sta_handle(self):
        from services.uplink import portal_worker, PortalState
        from unittest.mock import Mock, patch
        class Clock:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self, a, b): return a - b
            def sleep_ms(self, ms): self.now += ms
        clock = Clock()
        wifi = Mock()
        wifi.ap_configured = False
        wifi.open.side_effect = OSError(5)
        portal = PortalState()
        with patch("services.uplink.WifiSetup", return_value=wifi), patch("builtins.print"):
            portal_worker(clock, {"apName":"test","apPassword":"secret123"},
                          lambda: clock.now >= 1000, None, portal)
        self.assertIs(portal.wifi, wifi)
        wifi.close_listener.assert_called_once()


    def test_init_failure_backoff_and_safe_diagnostics(self):
        from services.uplink import portal_worker, PortalState
        from unittest.mock import Mock, patch
        clock = Mock()
        clock.ticks_ms.return_value = 0
        with patch("services.uplink.WifiSetup", side_effect=OSError("Wifi Not Started")), \
             patch("builtins.print") as output:
            attempts = iter((False, False, False, True))
            portal_worker(clock, {"apName":"test","apPassword":"secret123"},
                          lambda: next(attempts), None, PortalState())
        self.assertEqual([c.args[0] for c in clock.sleep_ms.call_args_list], [1000, 2000, 4000])
        self.assertIn("WIFI_INIT", output.call_args.args)
        self.assertIn("Wifi Not Started", output.call_args.args)
        self.assertNotIn("secret123", str(output.call_args_list))


    def test_time_sync_retries_failure_and_resyncs_on_route_change(self):
        from services.uplink import TimeSync
        from unittest.mock import Mock
        class Clock:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self, a, b): return a-b
        clock = Clock()
        sync = Mock(side_effect=[OSError(12), None, None, None])
        t = TimeSync(clock, sync)
        t.tick(None)
        self.assertEqual(sync.call_count, 0)
        t.tick("WIFI")
        clock.now = 59999
        t.tick("WIFI")
        self.assertEqual(sync.call_count, 1)
        clock.now = 60000
        t.tick("WIFI")
        self.assertEqual(sync.call_count, 2)
        clock.now += TimeSync.REFRESH_MS-1
        t.tick("WIFI")
        self.assertEqual(sync.call_count, 2)
        clock.now += 1
        t.tick("WIFI")
        self.assertEqual(sync.call_count, 3)
        t.tick("LTE")
        self.assertEqual(sync.call_count, 4)

    def test_lte_primary_uploads_without_ap_or_sta(self):
        from services.uplink import worker, PortalState
        from unittest.mock import Mock, patch
        class Clock:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self, a, b): return a-b
            def sleep_ms(self, ms): self.now += ms
        clock = Clock()
        modem = Mock()
        modem.signal_dbm = -73
        modem.ppp.isconnected.return_value = True
        modem.ppp.ifconfig.return_value = ("10.1.2.3",)
        queue = Queue()
        snapshots = []
        with patch("services.uplink.open_sta", side_effect=OSError("no WLAN")), \
             patch("services.uplink.load_wifi", return_value=None), \
             patch("services.uplink.open_board_cellular", return_value=modem), \
             patch("services.uplink.load_identity", return_value={"deviceId":"test","deviceKey":"key"}), \
             patch("services.uplink.load_cloud_profile", return_value={}), \
             patch("services.uplink.create_verified_transport", return_value=Transport(201)), \
             patch("services.uplink.TimeSync._ntp"), patch("builtins.print"):
            worker(clock, queue, {"apn":"internet","uploadEnabled":True},
                   lambda: bool(queue.acked), snapshots.append, PortalState())
        from unittest.mock import ANY
        modem.connect.assert_called_once_with("internet", register_timeout_ms=None, ppp_timeout_ms=60000, should_stop=ANY, on_progress=ANY)
        self.assertEqual(queue.acked, ["sample.json"])
        self.assertTrue(any(s["route"]=="LTE" and s["lte"]["signalStrengthDbm"]==-73 for s in snapshots))
        modem.disconnect.assert_called_once()

    def test_lte_retries_and_keeps_sta_off_when_connected(self):
        from services.uplink import worker, PortalState
        from unittest.mock import Mock, patch
        class Clock:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self, a,b): return a-b
            def sleep_ms(self, ms): self.now += ms
        clock = Clock()
        portal = PortalState()
        wifi = portal.wifi = Mock()
        active = [True]
        def sta_active(value=None):
            if value is not None: active[0] = value
            return active[0]
        wifi.sta.active.side_effect = sta_active
        wifi.sta.isconnected.side_effect = lambda: active[0]
        wifi.ap.active.return_value = False
        modem = Mock()
        modem.signal_dbm = -85
        modem.ppp.isconnected.return_value = True
        modem.ppp.ifconfig.return_value = ("10.0.0.1",)
        queue = Queue()
        queue.record = None
        snapshots = []
        attempts = []
        def open_modem(clock):
            self.assertFalse(active[0])
            attempts.append(clock.now)
            if len(attempts)==1: raise OSError("no modem")
            return modem
        with patch("services.uplink.open_board_cellular", side_effect=open_modem), \
             patch("services.uplink.load_wifi", return_value=("wifi","secret")), \
             patch("services.uplink.TimeSync._ntp"), patch("builtins.print"):
            worker(clock, queue, {"apn":"internet","uploadEnabled":True},
                   lambda: clock.now>=310000, snapshots.append, portal)
        self.assertEqual(attempts,[0,5000])
        self.assertFalse(any(s["route"]=="WIFI" for s in snapshots))
        wifi.sta.connect.assert_not_called()
        self.assertTrue(all(s["selectedMode"]=="LTE" for s in snapshots))
        self.assertTrue(any(s["route"]=="LTE" for s in snapshots))
        self.assertFalse(active[0])
        modem.connect.assert_called_once()

    def test_lte_retries_offline_without_saved_wifi(self):
        from services.uplink import worker, PortalState
        from unittest.mock import Mock, patch
        class Clock:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self,a,b): return a-b
            def sleep_ms(self,ms): self.now += ms
        clock=Clock()
        queue=Queue()
        attempts=[]
        def fail(clock):
            attempts.append(clock.now)
            raise OSError("modem unavailable")
        with patch("services.uplink.open_sta", side_effect=OSError("no WLAN")), \
             patch("services.uplink.load_wifi", return_value=None), \
             patch("services.uplink.open_board_cellular", side_effect=fail), patch("builtins.print"):
            worker(clock,queue,{"apn":"internet","uploadEnabled":True},
                   lambda:clock.now>=91000,None,PortalState())
        self.assertEqual(attempts,[0,5000,15000,35000,65000])
        self.assertEqual(queue.acked,[])

    def test_wifi_disconnected_never_dials_lte_and_retains_queue(self):
        from services.uplink import worker, PortalState
        from unittest.mock import Mock, patch
        class Clock:
            now=0
            def ticks_ms(self): return self.now
            def ticks_diff(self,a,b): return a-b
            def sleep_ms(self,ms): self.now+=ms
        clock=Clock()
        portal=PortalState()
        wifi=portal.wifi=Mock()
        wifi.name="BlueGuard-test"
        wifi.ap.active.return_value=True
        wifi.ap.ifconfig.return_value=("192.168.4.1",)
        wifi.sta.active.return_value=True
        wifi.sta.isconnected.return_value=False
        queue=Queue()
        snapshots=[]
        with patch("services.uplink.load_connectivity_mode",return_value="WIFI"), \
             patch("services.uplink.load_wifi",return_value=("saved","password")), \
             patch("services.uplink.open_board_cellular") as modem, \
             patch("services.uplink.create_verified_transport") as transport, patch("builtins.print"):
            worker(clock,queue,{"apn":"internet","uploadEnabled":True},
                   lambda:clock.now>=61000,snapshots.append,portal)
        modem.assert_not_called()
        transport.assert_not_called()
        self.assertEqual(wifi.sta.connect.call_count,3)
        self.assertEqual(queue.acked,[])
        self.assertTrue(all(s["selectedMode"]=="WIFI" and s["route"]=="OFFLINE" for s in snapshots))

    def test_sampling_can_persist_while_modem_is_initializing(self):
        import threading
        import tempfile
        from app.runtime import SystemClock
        from services.measurement_queue import MeasurementQueue
        from services.uplink import worker, PortalState
        from unittest.mock import Mock, patch
        stop=threading.Event()
        initializing=threading.Event()
        release=threading.Event()
        failures=[]
        def connect(*args,**kwargs):
            initializing.set()
            release.wait(3)
            raise OSError("still offline")
        modem=Mock()
        modem.connect.side_effect=connect
        modem.status="REGISTERING"
        modem.signal_dbm=None
        with tempfile.TemporaryDirectory() as folder:
            queue=MeasurementQueue(folder)
            def run():
                try:
                    worker(SystemClock(),queue,{"apn":"internet","uploadEnabled":True},
                           stop.is_set,None,PortalState())
                except BaseException as exc:
                    failures.append(exc)
            with patch("services.uplink.load_connectivity_mode",return_value="LTE"), \
                 patch("services.uplink.open_sta",side_effect=OSError("no WLAN")), \
                 patch("services.uplink.open_board_cellular",return_value=modem), patch("builtins.print"):
                thread=threading.Thread(target=run,daemon=True)
                thread.start()
                try:
                    self.assertTrue(initializing.wait(2))
                    for i in range(3):
                        queue.save({"measurementId":"sample%d"%i,"uptimeTicksMs":i*90000})
                    self.assertEqual(len(queue.names()),3)
                finally:
                    stop.set();release.set();thread.join(3)
                self.assertFalse(thread.is_alive())
                self.assertEqual(failures,[])
                self.assertEqual(len(queue.names()),3)

    def test_rejected_queue_record_does_not_block_other_readings(self):
        import tempfile
        from services.measurement_queue import MeasurementQueue
        from services.uplink import safe_rejection
        with tempfile.TemporaryDirectory() as folder:
            q=MeasurementQueue(folder)
            q.save({"measurementId":"a"})
            q.save({"measurementId":"b"})
            path,record=q.peek()
            self.assertEqual(record["measurementId"],"a")
            q.defer(path)
            path,record=q.peek()
            self.assertEqual(record["measurementId"],"b")
            q.acknowledge(path)
            self.assertEqual(q.peek()[1]["measurementId"],"a")
            self.assertEqual(q.names(),["a.json"])
        self.assertEqual(safe_rejection({"code":"VALIDATION_ERROR","body":{"error":{"details":[{"field":"measuredAt","message":"secret"},{"field":"private-value"}]}}}),("VALIDATION_ERROR",["measuredAt"]))

    def test_zero_ip_blocks_network_upload(self):
        from services.network import ppp_ready
        from unittest.mock import Mock
        modem=Mock()
        modem.isconnected.return_value=True
        modem.ifconfig.return_value=("0.0.0.0",)*4
        self.assertFalse(ppp_ready(modem))
        modem.ifconfig.return_value=("10.136.21.181",)*4
        self.assertTrue(ppp_ready(modem))

    def test_timestamp_rejected_record_retries_unknown_time_across_restart(self):
        import tempfile,os,json
        from services.measurement_queue import MeasurementQueue
        from services.uplink import send_pending
        from unittest.mock import Mock
        identity={"deviceId":"test","deviceKey":"test"}
        with tempfile.TemporaryDirectory() as folder:
            q=MeasurementQueue(folder)
            record={"measurementId":"sample","measuredAt":"2031-01-01T00:00:00Z","bootId":"boot","uptimeTicksMs":90000}
            q.save(record)
            path=os.path.join(folder,"sample.json")
            transport=Mock()
            transport.request.return_value={"status":422,"code":"TIMESTAMP_OUT_OF_RANGE"}
            send_pending(q,q.peek(),identity,transport)
            with open(path) as f:
                self.assertEqual(json.load(f),record)
            q=MeasurementQueue(folder)
            corrected=q.peek()[1]
            self.assertEqual(corrected,dict(record,measuredAt=None))
            transport.request.return_value={"status":503}
            send_pending(q,q.peek(),identity,transport)
            self.assertEqual(MeasurementQueue(folder).peek()[1],corrected)
            transport.request.return_value={"status":201}
            send_pending(q,q.peek(),identity,transport)
            self.assertEqual(q.names(),[])
            self.assertFalse(os.path.exists(path+".unknown-time"))

    def test_validation_error_does_not_rewrite_timestamp(self):
        import tempfile
        from services.measurement_queue import MeasurementQueue
        from services.uplink import send_pending
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as folder:
            q=MeasurementQueue(folder)
            record={"measurementId":"sample","measuredAt":"2026-12-13T00:00:00Z"}
            q.save(record)
            transport=Mock()
            transport.request.return_value={"status":422,"code":"VALIDATION_ERROR"}
            send_pending(q,q.peek(),{"deviceId":"test","deviceKey":"test"},transport)
            self.assertEqual(q.peek()[1],record)

    def test_clock_trust_survives_disconnect_but_requires_success(self):
        from services.uplink import TimeSync
        from unittest.mock import Mock
        clock=Mock()
        clock.ticks_ms.return_value=0
        sync=Mock(side_effect=[OSError(12),None])
        t=TimeSync(clock,sync)
        t.tick("LTE")
        self.assertFalse(t.synchronized)
        t.tick(None)
        t.tick("LTE")
        self.assertTrue(t.synchronized)
        t.tick(None)
        self.assertTrue(t.synchronized)
