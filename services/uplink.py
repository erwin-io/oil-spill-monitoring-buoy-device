"""Always-on protected AP and STA, with LTE fallback.
Runs separately from sampling. Never controls relays.
"""
import json
from drivers.a7670c_ppp import open_board_cellular
from services.device_identity import load_identity
from services.verified_https import load_cloud_profile, create_verified_transport
from services.wifi_setup import WifiSetup, load_wifi

PATH = "/api/v1/device/optical-measurements"

def upload_one(queue, identity, transport):
    pending = queue.peek()
    if pending is None:
        return None
    path, record = pending
    response = transport.request("POST", PATH, {
        "X-Device-ID": identity["deviceId"], "X-Device-Key": identity["deviceKey"]
    }, record)
    status = response.get("status")
    if status in (200, 201):
        queue.acknowledge(path)
    return status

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
    print("Network error:", stage, type(exc).__name__, "errno:", errno)


def worker(clock, queue, settings, should_stop=lambda: False, on_status=None, control=None):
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
    try:
        wifi = WifiSetup(settings["apName"], settings["apPassword"])
        wifi.control = control
    except Exception as exc:
        report(phase="WIFI_INIT_FAILED")
        print("Uplink unavailable:", type(exc).__name__)
        return
    report(phase="STARTING")
    cellular = None
    route = None
    last_sta = last_upload = None
    lte_attempted = False
    offline_since = clock.ticks_ms()
    synced = False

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
            stage = "WIFI_SETUP"
            try:
                # Both interfaces stay active irrespective of menu or link route.
                # The HTTP listener is bound only to the password-protected AP IP.
                changed = False
                try:
                    wifi.open()
                    changed = wifi.poll()
                except Exception as exc:
                    error_details("AP_PORTAL", exc)
                    # Preserve the protected AP; retry only the HTTP listener.
                    try:
                        wifi.close_listener()
                    except Exception:
                        pass
                if not wifi.sta.active():
                    wifi.sta.active(True)
                stage = "STA_LINK_CHECK"
                saved = load_wifi()
                if changed or (not wifi.sta.isconnected() and due(last_sta, 30000)):
                    last_sta = clock.ticks_ms()
                    if saved:
                        stage = "STA_CONNECT"
                        try:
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
                    # Prefer the connected STA; avoid competing default routes.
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
                    # Saved Wi-Fi gets a connection window. With no saved
                    # credentials, attempt LTE immediately. Never disable AP/STA.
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
                    synced = False
                if route:
                    report(route, "LINK_UP")
                    if not synced:
                        try:
                            import ntptime
                            ntptime.settime()
                        except Exception:
                            pass
                        synced = True
                        print("Uplink route:", route)
                    if settings.get("uploadEnabled") is True and due(last_upload, 5000):
                        last_upload = clock.ticks_ms()
                        try:
                            status = upload_one(queue, load_identity(),
                                                create_verified_transport(load_cloud_profile()))
                            if status not in (None, 200, 201):
                                print("Upload retained; HTTP status:", status)
                        except Exception as exc:
                            error_details("UPLOAD", exc)
                else:
                    report(phase="STA_CONNECTING" if saved else "WIFI_SETUP")
            except Exception as exc:
                error_details(stage, exc)
                release_cellular()
                route, synced = None, False
                report(phase="RETRY")
                clock.sleep_ms(5000)
            clock.sleep_ms(1000)
    finally:
        release_cellular()
        try:
            wifi.close()
        except Exception as exc:
            error_details("AP_CLOSE", exc)
        try:
            wifi.sta.active(False)
        except Exception as exc:
            error_details("STA_STOP", exc)
        report(phase="STOPPED")
