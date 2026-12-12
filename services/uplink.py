"""Independent AP server and cloud uplink workers; main thread owns hardware."""
import json
import _thread
import gc


def open_board_cellular(clock):
    # LTE code is not needed in memory while STA is connected.
    from drivers.a7670c_ppp import open_board_cellular as open_cellular
    return open_cellular(clock)
from services.device_identity import load_identity
from services.verified_https import load_cloud_profile, create_verified_transport
from services.wifi_setup import WifiSetup, load_wifi

PATH = "/api/v1/device/optical-measurements"

def upload_one(queue, identity, transport):
    pending = queue.peek()
    if pending is None:
        return None
    return send_pending(queue, pending, identity, transport).get("status")


def send_pending(queue, pending, identity, transport):
    path, record = pending
    response = transport.request("POST", PATH, {
        "X-Device-ID": identity["deviceId"], "X-Device-Key": identity["deviceKey"]
    }, record)
    status = response.get("status")
    if status in (200, 201):
        queue.acknowledge(path)
    return response

def native_memory():
    try:
        import esp32
        regions = esp32.idf_heap_info(esp32.HEAP_DATA)
        return sum(r[1] for r in regions), max(r[2] for r in regions)
    except (ImportError, AttributeError, ValueError, OSError):
        return -1, -1


def upload_memory_ready(wifi):
    # Give an active portal request priority over starting a new handshake.
    # No lock is held through TLS, so AP can still accept during uploads.
    if getattr(wifi, "http_busy", False) is True:
        return False
    gc.collect()
    return not hasattr(gc, "mem_free") or gc.mem_free() >= 24576


def network_status(wifi, route=None, phase="IDLE"):
    """Actual interface state, not internet or cloud reachability."""
    result = {"route": route or "OFFLINE", "phase": phase,
              "ap": {"active": None, "portalReady": None, "ip": None},
              "sta": {"active": None, "connected": None, "ip": None}}
    if wifi is None:
        return result
    for name, interface in (("ap", wifi.ap), ("sta", wifi.sta)):
        state = result[name]
        try:
            state["active"] = bool(interface.active())
            if name == "sta":
                state["connected"] = bool(interface.isconnected()) if state["active"] else False
            else:
                state["portalReady"] = state["active"] and wifi.server is not None
                if state["portalReady"]:
                    state["ssid"] = wifi.name
            if state["active"] and (name == "ap" or state["connected"]):
                state["ip"] = interface.ifconfig()[0]
        except Exception:
            pass
    return result

def error_details(stage, exc):
    # Never print exception messages or Wi-Fi credentials.
    errno = exc.args[0] if exc.args and type(exc.args[0]) is int else None
    # ESP32 WLAN sometimes raises an OSError with a textual driver reason.
    # Only print known, credential-free reasons; never print arbitrary input.
    reason = exc.args[0] if exc.args and isinstance(exc.args[0], str) else ""
    known = ("Wifi Not Init", "Wifi Not Initialized", "Wifi Not Started",
             "Wifi Invalid Mode", "Wifi Internal Error", "Wifi Invalid Arg",
             "Wifi Invalid Interface", "Wifi Timeout", "WiFi Out of Memory", "AP address not ready",
             "timed out", "ETIMEDOUT", "EAGAIN")
    detail = reason if reason in known else ("text error" if reason else "")
    if isinstance(exc, AttributeError):
        # Attribute errors from known runtime APIs can be logged without
        # including arbitrary exception strings or credential values.
        for name in ("isalnum", "SSLContext", "PROTOCOL_TLS_CLIENT", "CERT_REQUIRED",
                     "verify_mode", "load_verify_locations", "wrap_socket",
                     "getaddrinfo", "write", "read", "peek", "acknowledge"):
            if ("'" + name + "'") in reason:
                detail = "missing API: " + name
                break
    if stage == "UPLOAD_HTTPS" and isinstance(reason, str) and reason.startswith("HTTPS stage:"):
        detail = reason
    print("Network error:", stage, type(exc).__name__, "errno:", errno, detail)


class PortalState:
    """Single producer publishes references/counters; cloud never handles HTTP."""
    def __init__(self):
        self.wifi = None
        self.revision = 0
        # Serialize only shared radio configuration. Never hold across HTTP,
        # TLS, NTP, PPP or optical operations.
        self.radio_lock = _thread.allocate_lock()


def portal_worker(clock, settings, should_stop, control, portal):
    wifi = portal.wifi
    requests = 0
    last_report = clock.ticks_ms()
    worst_ms = 0
    retry_ms = 1000
    print("AP worker: starting")
    try:
        while not should_stop():
            stage = "WIFI_INIT"
            try:
                if wifi is None:
                    print("AP worker: initializing Wi-Fi")
                    wifi = WifiSetup(settings["apName"], settings["apPassword"])
                    wifi.control = control
                    wifi.radio_lock = portal.radio_lock
                stage = "AP_OPEN"
                if portal.wifi is None:
                    print("AP worker: opening protected AP")
                with portal.radio_lock:
                    wifi.open()
                portal.wifi = wifi
                stage = "AP_HTTP_ACCEPT"
                started = clock.ticks_ms()
                if wifi.poll():
                    portal.revision += 1
                duration = clock.ticks_diff(clock.ticks_ms(), started)
                worst_ms = max(worst_ms, duration)
                requests += 1
                if clock.ticks_diff(clock.ticks_ms(), last_report) >= 60000:
                    import gc
                    free = gc.mem_free() if hasattr(gc, "mem_free") else -1
                    native_free, native_block = native_memory()
                    print("AP service: polls=%d max_poll_ms=%d free_heap_bytes=%d native_free=%d native_largest=%d" %
                          (requests, worst_ms, free, native_free, native_block))
                    requests, worst_ms, last_report = 0, 0, clock.ticks_ms()
                retry_ms = 1000
                clock.sleep_ms(20)
            except Exception as exc:
                if stage == "AP_OPEN" and wifi is not None:
                    detail = getattr(wifi, "stage", None)
                    if isinstance(detail, str):
                        stage = detail
                error_details(stage, exc)
                if wifi is not None:
                    try:
                        wifi.close_listener()
                    except Exception:
                        pass
                    # An AP setup failure must not stall cloud connectivity.
                    # The failed security setup leaves the AP inactive; retry
                    # it separately while the uplink owns STA.
                    portal.wifi = wifi
                clock.sleep_ms(retry_ms)
                retry_ms = min(15000, retry_ms * 2)
    finally:
        if wifi is not None:
            try:
                with portal.radio_lock:
                    wifi.close()
            except Exception as exc:
                error_details("AP_CLOSE", exc)


class TimeSync:
    """Retry failed NTP without blocking optical or AP tasks."""
    RETRY_MS = 60000
    REFRESH_MS = 6 * 60 * 60 * 1000

    def __init__(self, clock, synchronize=None):
        self.clock = clock
        self.synchronize = synchronize or self._ntp
        self.route = None
        self.last_attempt = None
        self.interval = self.RETRY_MS

    @staticmethod
    def _ntp():
        import ntptime
        ntptime.settime()

    def tick(self, route):
        if route != self.route:
            self.route = route
            self.last_attempt = None
        if not route:
            return
        now = self.clock.ticks_ms()
        if self.last_attempt is not None and self.clock.ticks_diff(now, self.last_attempt) < self.interval:
            return
        try:
            self.synchronize()
            self.interval = self.REFRESH_MS
            print("Clock synchronized via", route)
        except Exception as exc:
            self.interval = self.RETRY_MS
            error_details("NTP_SYNC", exc)
        finally:
            self.last_attempt = self.clock.ticks_ms()


def worker(clock, queue, settings, should_stop, on_status, portal):
    """STA/LTE, NTP and TLS only. No AP server work or AP teardown here."""
    wifi = None
    last_status = None
    def report(route=None, phase="IDLE"):
        nonlocal last_status
        status = network_status(wifi, route, phase)
        if status != last_status:
            last_status = status
            if on_status is not None:
                on_status(status)
            print("Network status:", json.dumps(status))

    while portal.wifi is None and not should_stop():
        clock.sleep_ms(100)
    if should_stop():
        return
    wifi = portal.wifi
    report(phase="STARTING")
    cellular = None
    route = None
    last_sta = last_upload = None
    seen_revision = -1
    saved = None
    upload_delay = 5000
    retry_delay = 5000
    lte_attempted = False
    offline_since = clock.ticks_ms()
    time_sync = TimeSync(clock)

    def due(last, interval):
        return last is None or clock.ticks_diff(clock.ticks_ms(), last) >= interval

    def release_cellular():
        nonlocal cellular
        if cellular is not None:
            try:
                cellular.disconnect()
            except Exception as exc:
                error_details("LTE_DISCONNECT", exc)
            cellular = None

    try:
        while not should_stop():
            stage = "STA_LINK_CHECK"
            try:
                with portal.radio_lock:
                    if not wifi.sta.active():
                        wifi.sta.active(True)
                revision = portal.revision
                changed = revision != seen_revision
                if changed:
                    saved = load_wifi()
                    seen_revision = revision
                if changed or (not wifi.sta.isconnected() and due(last_sta, 30000)):
                    last_sta = clock.ticks_ms()
                    if saved and (not wifi.sta.isconnected() or revision != 0 and changed):
                        stage = "STA_CONNECT"
                        try:
                            with portal.radio_lock:
                                try:
                                    wifi.sta.disconnect()
                                except OSError:
                                    pass
                                wifi.sta.connect(*saved)
                        except Exception as exc:
                            error_details(stage, exc)
                            report(route if route == "LTE" else None, "STA_RETRY")
                previous = route
                if wifi.sta.isconnected():
                    release_cellular()
                    route = "WIFI"
                    lte_attempted = False
                    offline_since = clock.ticks_ms()
                elif cellular is not None and cellular.ppp.isconnected():
                    route = "LTE"
                else:
                    if cellular is not None:
                        release_cellular()
                        lte_attempted = False
                        offline_since = clock.ticks_ms()
                    if previous == "WIFI":
                        offline_since = clock.ticks_ms()
                    route = None
                    if not lte_attempted and (not saved or due(offline_since, 30000)):
                        lte_attempted = True
                        report(phase="LTE_CONNECTING")
                        try:
                            cellular = open_board_cellular(clock)
                            cellular.connect(settings["apn"], register_timeout_ms=15000,
                                             ppp_timeout_ms=15000)
                            route = "LTE"
                        except Exception as exc:
                            error_details("LTE_CONNECT", exc)
                            release_cellular()
                if previous != route:
                    last_upload = None
                    retry_delay = upload_delay = 5000
                if route:
                    report(route, "LINK_UP")
                    if previous != route:
                        print("Uplink route:", route)
                time_sync.tick(route)
                if route:
                    if settings.get("uploadEnabled") is True and due(last_upload, upload_delay):
                        if not upload_memory_ready(wifi):
                            print("Cloud upload deferred: AP busy or low Python heap; queue retained")
                            last_upload = clock.ticks_ms()
                            upload_delay = 5000
                            clock.sleep_ms(250)
                            continue
                        upload_stage = "UPLOAD_QUEUE"
                        pending = identity = profile = transport = response = None
                        try:
                            pending = queue.peek()
                            if pending is None:
                                upload_delay = 5000
                            else:
                                # Only allocate TLS/CA/credentials when a queued record exists.
                                upload_stage = "UPLOAD_IDENTITY"
                                identity = load_identity()
                                upload_stage = "UPLOAD_PROFILE"
                                profile = load_cloud_profile()
                                upload_stage = "UPLOAD_TRANSPORT"
                                transport = create_verified_transport(profile)
                                upload_stage = "UPLOAD_HTTPS"
                                response = send_pending(queue, pending, identity, transport)
                                status = response.get("status")
                                if status in (200, 201):
                                    print("Cloud upload accepted:", status)
                                    retry_delay = 5000
                                    upload_delay = 1000
                                else:
                                    print("Upload retained; HTTP status:", status)
                                    upload_delay = retry_delay
                                    retry_delay = min(60000, retry_delay * 2)
                                    if status == 429:
                                        retry_after = response.get("retryAfter")
                                        if type(retry_after) is int and 1 <= retry_after <= 300:
                                            upload_delay = max(upload_delay, retry_after * 1000)
                        except Exception as exc:
                            error_details(upload_stage, exc)
                            upload_delay = retry_delay
                            retry_delay = min(60000, retry_delay * 2)
                        finally:
                            pending = identity = profile = transport = response = None
                            gc.collect()
                            last_upload = clock.ticks_ms()
                else:
                    report(phase="STA_CONNECTING" if saved else "WIFI_SETUP")
            except Exception as exc:
                error_details(stage, exc)
                release_cellular()
                route = None
                time_sync.tick(None)
                report(phase="RETRY")
                clock.sleep_ms(1000)
            clock.sleep_ms(250)
    finally:
        release_cellular()
        try:
            with portal.radio_lock:
                wifi.sta.active(False)
        except Exception as exc:
            error_details("STA_STOP", exc)
        report(phase="STOPPED")
