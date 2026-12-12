"""Independent AP server and cloud uplink workers; main thread owns hardware."""
import json
import _thread
import gc


def open_board_cellular(clock):
    # Import only when the uplink needs to connect the modem.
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


def network_status(wifi, route=None, phase="IDLE", sta=None, cellular=None):
    """Actual interface state, not internet or cloud reachability."""
    result = {"route": route or "OFFLINE", "phase": phase,
              "ap": {"active": None, "portalReady": None, "ip": None},
              "sta": {"active": None, "connected": None, "ip": None},
              "lte": cellular or {"state": "NOT_CONNECTED", "signalStrengthDbm": None, "ip": None}}
    for name, interface in (("ap", wifi.ap if wifi is not None else None),
                            ("sta", sta if sta is not None else (wifi.sta if wifi is not None else None))):
        if interface is None:
            continue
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


def open_sta():
    import network
    return network.WLAN(network.STA_IF)


def worker(clock, queue, settings, should_stop, on_status, portal):
    """LTE-first; STA fallback only, AP maintenance independent of uplink."""
    from config import (WIFI_STA_FALLBACK, LTE_REGISTRATION_TIMEOUT_MS,
                        LTE_PPP_TIMEOUT_MS, LTE_RETRY_INITIAL_MS,
                        LTE_RETRY_MAX_MS, LTE_WIFI_RECHECK_MS)
    wifi = None
    sta = None
    cellular = None
    lte_state = "NOT_CONNECTED"
    signal_dbm = None
    lte_error = None
    last_status = None
    route = None
    last_sta = last_upload = last_lte = None
    seen_revision = -1
    saved = None
    upload_delay = retry_delay = 5000
    lte_delay = LTE_RETRY_INITIAL_MS
    time_sync = TimeSync(clock)

    def due(last, interval):
        return last is None or clock.ticks_diff(clock.ticks_ms(), last) >= interval

    def report(phase="IDLE"):
        nonlocal last_status
        ip = None
        if route == "LTE" and cellular is not None:
            try:
                ip = cellular.ppp.ifconfig()[0]
            except Exception:
                pass
        status = network_status(wifi, route, phase, sta,
                                {"state": lte_state, "signalStrengthDbm": signal_dbm, "ip": ip, "lastError": lte_error})
        if status != last_status:
            last_status = status
            if on_status is not None:
                on_status(status)
            print("Network status:", json.dumps(status))

    def release_cellular():
        nonlocal cellular
        if cellular is not None:
            try:
                cellular.disconnect()
            except Exception as exc:
                error_details("LTE_DISCONNECT", exc)
            cellular = None

    def disable_sta():
        if sta is not None:
            with portal.radio_lock:
                if sta.active():
                    sta.active(False)

    report("STARTING")
    try:
        while not should_stop():
            stage = "LINK_CHECK"
            try:
                # The AP constructor/listener may fail or not have started yet.
                # LTE does not wait for it. STA is optional and independently acquired.
                wifi = portal.wifi
                if sta is None:
                    try:
                        with portal.radio_lock:
                            sta = wifi.sta if wifi is not None else open_sta()
                    except Exception as exc:
                        error_details("STA_INIT", exc)
                revision = portal.revision
                changed = revision != seen_revision
                if changed:
                    try:
                        saved = load_wifi() if WIFI_STA_FALLBACK else None
                    except Exception as exc:
                        saved = None
                        error_details("STA_SETTINGS", exc)
                    seen_revision = revision

                previous = route
                if cellular is not None and cellular.ppp is not None and cellular.ppp.isconnected():
                    route = "LTE"
                    lte_state = "PPP_CONNECTED"
                    # Do not enable STA while PPP owns the default route.
                    disable_sta()
                else:
                    if cellular is not None:
                        release_cellular()
                        lte_state = "LINK_LOST"
                        last_lte = None
                    wifi_up = False
                    if sta is not None and WIFI_STA_FALLBACK and saved:
                        try:
                            wifi_up = sta.active() and sta.isconnected()
                        except Exception:
                            pass
                    route = "WIFI" if wifi_up else None
                    interval = max(lte_delay, LTE_WIFI_RECHECK_MS) if wifi_up and last_lte is not None else lte_delay
                    if due(last_lte, interval):
                        stage = "LTE_CONNECT"
                        route = None
                        time_sync.tick(None)
                        # Never dial PPP with an active STA route. If no WLAN handle
                        # exists (AP/WLAN init failed), LTE may still operate.
                        try:
                            disable_sta()
                            lte_state = "CONNECTING"
                            lte_error = None
                            signal_dbm = None
                            report("LTE_CONNECTING")
                            cellular = open_board_cellular(clock)
                            cellular.connect(settings["apn"],
                                             register_timeout_ms=LTE_REGISTRATION_TIMEOUT_MS,
                                             ppp_timeout_ms=LTE_PPP_TIMEOUT_MS)
                            if not cellular.ppp.isconnected():
                                raise OSError("PPP link not ready")
                            signal_dbm = cellular.signal_dbm
                            route = "LTE"
                            lte_state = "PPP_CONNECTED"
                            lte_delay = LTE_RETRY_INITIAL_MS
                        except Exception as exc:
                            if cellular is not None:
                                signal_dbm = cellular.signal_dbm
                                lte_state = cellular.status
                            else:
                                lte_state = "MODEM_UNAVAILABLE"
                            # Only fixed driver codes or exception class names;
                            # never print raw modem replies, APN, or credentials.
                            code = getattr(exc, "code", None)
                            if isinstance(code, str) and 1 <= len(code) <= 40 and all(
                                    c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_" for c in code):
                                lte_error = code
                            else:
                                lte_error = type(exc).__name__
                            print("LTE failure stage:", lte_state, "reason:", lte_error)
                            error_details("LTE_CONNECT", exc)
                            release_cellular()
                            lte_delay = min(LTE_RETRY_MAX_MS, lte_delay * 2) if last_lte is not None else LTE_RETRY_INITIAL_MS
                            last_sta = None
                        finally:
                            last_lte = clock.ticks_ms()

                    if route != "LTE" and sta is not None and WIFI_STA_FALLBACK and saved:
                        stage = "STA_FALLBACK"
                        with portal.radio_lock:
                            if not sta.active():
                                sta.active(True)
                            if (changed and revision != 0) or (not sta.isconnected() and due(last_sta, 30000)):
                                last_sta = clock.ticks_ms()
                                try:
                                    sta.disconnect()
                                except OSError:
                                    pass
                                sta.connect(*saved)
                        route = "WIFI" if sta.isconnected() else None
                    elif route != "LTE":
                        route = None
                        disable_sta()
                if should_stop():
                    break
                if previous != route:
                    last_upload = None
                    retry_delay = upload_delay = 5000
                    if route:
                        print("Uplink route:", route)
                if route:
                    report("LINK_UP")
                else:
                    report("STA_CONNECTING" if saved and WIFI_STA_FALLBACK else "LTE_RETRY_WAIT")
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
                                    print("Cloud upload accepted:", status, "via", route)
                                    retry_delay = 5000
                                    upload_delay = 1000
                                else:
                                    print("Upload retained; HTTP status:", status, "via", route)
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
            except Exception as exc:
                error_details(stage, exc)
                release_cellular()
                route = None
                lte_state = "LINK_ERROR"
                lte_error = type(exc).__name__
                last_lte = clock.ticks_ms()
                time_sync.tick(None)
                report("RETRY")
                clock.sleep_ms(1000)
            clock.sleep_ms(250)
    finally:
        release_cellular()
        route = None
        lte_state = "NOT_CONNECTED"
        signal_dbm = None
        try:
            disable_sta()
        except Exception as exc:
            error_details("STA_STOP", exc)
        report("STOPPED")
