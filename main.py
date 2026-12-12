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

if __name__ == "__main__":
    if sys.implementation.name == "micropython":
        print("BlueGuard boot: loading runtime")
        from app.monitor import startup_settings
        from app.mode_control import ModeControl, current_mode, serial_selected, MAINTENANCE
        print("BlueGuard boot: loading settings")
        settings = startup_settings()
        if settings is not None:
            print("BlueGuard boot: mode", current_mode(settings))
        if settings is not None:
            try:
                if current_mode(settings) == MAINTENANCE and serial_selected(settings):
                    run_terminal()
                else:
                    ModeControl(settings).serve()
            except KeyboardInterrupt:
                print("Stopped; use REPL mode script before reset.")
    else:
        print("BlueGuard: run python -m unittest discover -s tests -v for offline checks.")
