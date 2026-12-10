"""LTE-first uplink, protected AP setup and saved STA fallback.
Runs separately from sampling. Never controls relays.
"""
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

def worker(clock, queue, settings, should_stop=lambda: False):
    wifi = WifiSetup(settings["apName"], settings["apPassword"])
    cellular = None
    route = None
    last_lte = last_sta = last_upload = None
    synced = False

    def due(last, interval):
        return last is None or clock.ticks_diff(clock.ticks_ms(), last) >= interval

    while not should_stop():
        try:
            if route == "LTE" and not cellular.ppp.isconnected():
                cellular.disconnect()
                cellular, route, synced = None, None, False
            if route == "WIFI" and not wifi.sta.isconnected():
                route, synced = None, False
            if route is None:
                # Saved Wi-Fi can recover while LTE is in backoff.
                if wifi.sta.isconnected():
                    route = "WIFI"
                elif due(last_lte, 120000):
                    wifi.close()
                    wifi.sta.active(False)
                    try:
                        cellular = open_board_cellular(clock)
                        cellular.connect(settings["apn"], register_timeout_ms=15000,
                                         ppp_timeout_ms=15000)
                        route = "LTE"
                    except Exception:
                        if cellular is not None:
                            cellular.disconnect()
                        cellular = None
                        last_sta = None
                    last_lte = clock.ticks_ms()
                if route is None:
                    wifi.open()
                    changed = wifi.poll()
                    if changed or due(last_sta, 30000):
                        last_sta = clock.ticks_ms()
                        saved = load_wifi()
                        if saved:
                            wifi.sta.active(True)
                            wifi.sta.disconnect()
                            wifi.sta.connect(*saved)
            if route:
                wifi.close()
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
                    status = upload_one(queue, load_identity(),
                                        create_verified_transport(load_cloud_profile()))
                    if status not in (None, 200, 201):
                        print("Upload retained; HTTP status:", status)
                        clock.sleep_ms(30000)
        except Exception as exc:
            print("Uplink unavailable:", type(exc).__name__)
            if cellular is not None:
                try:
                    cellular.disconnect()
                except Exception:
                    pass
                cellular = None
            if route == "WIFI":
                wifi.sta.disconnect()
                last_sta = None
            route, synced = None, False
            clock.sleep_ms(5000)
        clock.sleep_ms(1000)

    # Release interfaces after a requested stop (network calls can take time).
    if cellular is not None:
        try:
            cellular.disconnect()
        except Exception:
            pass
    wifi.close()
    wifi.sta.active(False)
