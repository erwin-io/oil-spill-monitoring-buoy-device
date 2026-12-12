"""BlueGuard entry point: autonomous by default; optional explicit bench mode."""
import sys

def run_terminal():
    from app.monitor import startup_settings, relay, run, NetworkRuntime
    from app.runtime import SystemClock
    from app.sampling import SamplingCycle
    from app.terminal import menu
    from drivers.as7341 import SpectralSensor
    from config import PUMP_PIN, I2C_SDA, I2C_SCL
    from machine import I2C, Pin
    settings = startup_settings()
    if settings is None:
        return
    pump = relay(PUMP_PIN, settings["pumpActiveLow"])
    network = None
    try:
        clock = SystemClock()
        network = NetworkRuntime(settings, clock)
        network.start()
        def cycle_factory():
            bus = I2C(0, sda=Pin(I2C_SDA), scl=Pin(I2C_SCL), freq=100000, timeout=50000)
            return SamplingCycle(clock, pump, SpectralSensor(bus, clock))
        def autonomous():
            print("Exit with Q, then set_mode('AUTO') and reset to resume automatic operation.")
        menu(cycle_factory, pump, autonomous)
    finally:
        pump(False)
        if network is not None:
            network.stop()

def reserve_native_wifi():
    """Reserve the native WLAN driver before Python expands its heap.

    No activation, connection, HTTP listener, settings read or worker startup
    here. The ESP32 WLAN constructor initializes the shared native driver.
    """
    print("BlueGuard boot: reserving native Wi-Fi")
    try:
        import network
        network.WLAN(network.AP_IF)
        network.WLAN(network.STA_IF)
        print("BlueGuard boot: native Wi-Fi ready")
        return True
    except (OSError, MemoryError) as exc:
        if exc.args and exc.args[0] == "WiFi Out of Memory":
            print("BlueGuard boot: WiFi Out of Memory; hardware reset recommended")
        else:
            print("BlueGuard boot: Wi-Fi reservation failed:", type(exc).__name__)
        return False


def run_device():
    # Keep this before importing app.monitor, mode_control or uplink.
    reserve_native_wifi()
    print("BlueGuard boot: loading runtime")
    from app.monitor import startup_settings
    from app.mode_control import ModeControl, current_mode, serial_selected, MAINTENANCE
    print("BlueGuard boot: loading settings")
    settings = startup_settings()
    if settings is not None:
        print("BlueGuard boot: mode", current_mode(settings))
        try:
            if current_mode(settings) == MAINTENANCE and serial_selected(settings):
                run_terminal()
            else:
                ModeControl(settings).serve()
        except KeyboardInterrupt:
            print("Stopped; use REPL mode script before reset.")


if __name__ == "__main__":
    if sys.implementation.name == "micropython":
        run_device()
    else:
        print("BlueGuard: run python -m unittest discover -s tests -v for offline checks.")
