"""BlueGuard entry point: autonomous by default; optional explicit bench mode."""
import sys

def run_terminal():
    from app.monitor import startup_settings, relay, run
    from app.runtime import SystemClock
    from app.sampling import SamplingCycle
    from app.terminal import menu, off
    from drivers.as7341 import SpectralSensor
    from config import PUMP_PIN, UV_PIN, I2C_SDA, I2C_SCL
    from machine import I2C, Pin
    settings = startup_settings()
    if settings is None:
        return
    pump = relay(PUMP_PIN, settings["pumpActiveLow"])
    uv = None
    try:
        uv = relay(UV_PIN, settings["uvActiveLow"])
        clock = SystemClock()
        def cycle_factory():
            bus = I2C(0, sda=Pin(I2C_SDA), scl=Pin(I2C_SCL), freq=100000, timeout=50000)
            return SamplingCycle(clock, pump, SpectralSensor(bus, clock), uv)
        started = [False]
        def autonomous():
            if started[0]:
                print("Restart before entering autonomous mode again; the previous uplink worker may still be shutting down.")
                return
            started[0] = True
            run()
        menu(cycle_factory, pump, uv, autonomous)
    finally:
        if uv is None:
            pump(False)
        else:
            off(pump, uv)

if __name__ == "__main__":
    if sys.implementation.name == "micropython":
        from app.monitor import startup_settings, run
        settings = startup_settings()
        if settings is not None:
            if settings.get("bootMode") == "calibration":
                run_terminal()
            else:
                run()
    else:
        print("BlueGuard: run python -m unittest discover -s tests -v for offline checks.")
