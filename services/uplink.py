"""Isolated worker: LTE first, saved Wi-Fi fallback, durable retries.
Never touches pump or UV. The new AS7343 ingestion endpoint is opt-in
until the API contract is implemented; the old AS7341 endpoint is not reused.
"""
from drivers.a7670c_ppp import open_board_cellular
from services.device_identity import load_identity
from services.verified_https import load_cloud_profile, create_verified_transport
from services.wifi_setup import WifiSetup, load_wifi


def sync_time():
    import ntptime
    ntptime.settime()


def worker(clock, queue, settings):
    wifi = WifiSetup(settings["apName"], settings["apPassword"])
    cellular = None
    route = None
    retry_at = None
    wifi_attempt = None
    synced_route = None
    last_sync = None
    while True:
        try:
            now = clock.ticks_ms()
            if route == "LTE" and not cellular.ppp.isconnected():
                cellular.disconnect()
                cellular, route = None, None
            if route == "WIFI" and not wifi.sta.isconnected():
                route = None
            if route is None:
                if retry_at is None or clock.ticks_diff(now, retry_at) >= 120000:
                    if cellular:
                        cellular.disconnect()
                    wifi.sta.active(False)
                    try:
                        cellular = open_board_cellular(clock)
                        cellular.connect(settings["apn"], register_timeout_ms=15000,
                                         ppp_timeout_ms=15000)
                        route = "LTE"
                        wifi.close()
                    except Exception:
                        if cellular:
                            cellular.disconnect()
                        cellular = None
                        wifi_attempt = None
                    retry_at = clock.ticks_ms()
                if route is None:
                    wifi.open()
                    changed = wifi.poll()
                    now = clock.ticks_ms()
                    if changed or wifi_attempt is None or clock.ticks_diff(now, wifi_attempt) >= 30000:
                        wifi_attempt = now
                        saved = load_wifi()
                        if saved:
                            wifi.sta.active(True)
                            wifi.sta.disconnect()
                            wifi.sta.connect(*saved)
                    if wifi.sta.isconnected():
                        route = "WIFI"
            if route == "WIFI":
                # Keep working Wi-Fi; retry LTE only after Wi-Fi is lost.
                if wifi.poll():
                    wifi.sta.disconnect()
                    wifi_attempt = None
                    route = None
                    continue
            if route:
                now = clock.ticks_ms()
                if route != synced_route or last_sync is None or clock.ticks_diff(now, last_sync) >= 600000:
                    synced_route, last_sync = route, now
                    try:
                        sync_time()
                    except Exception:
                        pass
                if settings.get("uploadEnabled") is True:
                    pending = queue.peek()
                    if pending:
                        path, record = pending
                        identity = load_identity()
                        transport = create_verified_transport(load_cloud_profile())
                        response = transport.request("POST", "/api/v1/device/optical-measurements",
                            {"X-Device-ID": identity["deviceId"], "X-Device-Key": identity["deviceKey"]},
                            record)
                        if response.get("status") in (200, 201):
                            queue.acknowledge(path)
                        elif response.get("status") in (429, 503):
                            clock.sleep_ms(response.get("retryAfter", 30) * 1000)
                        else:
                            clock.sleep_ms(30000)
        except Exception:
            if cellular:
                try:
                    cellular.disconnect()
                except Exception:
                    pass
                cellular = None
            route = None
            synced_route = None
            clock.sleep_ms(5000)
        clock.sleep_ms(1000)
