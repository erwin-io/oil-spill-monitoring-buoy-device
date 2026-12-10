"""BlueGuard Module D startup: real resident software service, no fake oil readings.

MicroPython executes this on boot. Physical modem/actuators remain electrically
gated, but their absence never prevents the local scheduler and diagnostics.
"""
from app.controller import DeviceController
from app.runtime import FirmwareRuntime, SystemClock
from config import default_config, default_hardware_config
from drivers.unbound import UnboundBoard

RUNTIME = None
CLOUD = None


def run(board=None, settings=None, hardware=None):
    """Validate and start services without requiring a Module E optical sensor."""
    if board is None:
        board = UnboundBoard()
    if settings is None:
        settings = default_config()
    if hardware is None:
        hardware = default_hardware_config()
    return DeviceController(board, settings, hardware).start()


def status():
    """Inspection from Thonny after Ctrl+C; never triggers hardware activity."""
    if RUNTIME is None:
        return {"state": "NOT_STARTED"}
    snapshot = RUNTIME.snapshot()
    if CLOUD is not None:
        snapshot.update(CLOUD.snapshot())
    return snapshot


def serve_forever(board=None, settings=None, hardware=None, clock=None,
                  output=print, max_ticks=None, cloud_service=None):
    """Run the Module D heartbeat and scheduler. Ctrl+C releases the REPL.

    max_ticks is for finite deterministic tests only; normal boot is resident.
    """
    global RUNTIME, CLOUD
    RUNTIME = None
    CLOUD = None
    if settings is None:
        settings = default_config()
    startup = run(board=board, settings=settings, hardware=hardware)
    output("BlueGuard Buoy | " + startup["state"] + " | " + startup["reason"])
    if startup["state"] == "FAULT":
        return startup
    if clock is None:
        clock = SystemClock()
    RUNTIME = FirmwareRuntime(startup, settings, clock)
    output("Module D local services active | sensor=NOT_INSTALLED | modem=STARTING_IF_PROVISIONED")
    if cloud_service is None:
        import sys
        if sys.implementation.name == "micropython":
            try:
                from services.cellular_runtime import CellularService
                from services.provisioning import ProvisioningStore
                cloud_service = CellularService(clock, ProvisioningStore())
            except Exception as exc:
                output("BlueGuard cellular setup unavailable | " + type(exc).__name__)
    CLOUD = cloud_service
    cloud_status = None
    pairing_status = None
    loops = 0
    try:
        while True:
            if CLOUD is not None:
                try:
                    CLOUD.tick()
                    if CLOUD.status != cloud_status:
                        cloud_status = CLOUD.status
                        output("BlueGuard cellular | " + cloud_status)
                    # Console-only status; never expose the nonce or deviceKey.
                    current_pairing = CLOUD.snapshot().get("pairing")
                    if current_pairing and current_pairing != pairing_status:
                        pairing_status = current_pairing
                        output("BlueGuard pairing | " + pairing_status)
                except Exception as exc:
                    output("BlueGuard cellular fault | " + type(exc).__name__)
            event = RUNTIME.tick()
            if event:
                output(event)
            if max_ticks is not None:
                loops += 1
                if loops >= max_ticks:
                    return status()
            clock.sleep_ms(250)
    except KeyboardInterrupt:
        output("BlueGuard service stopped by operator; hardware outputs untouched")
        return status()


if __name__ == "__main__":
    # CPython on the developer PC does not enter an unbounded loop.
    try:
        import sys
        if sys.implementation.name == "micropython":
            from app.monitor import run as monitor
            monitor()
        else:
            print("BlueGuard Buoy | " + run()["state"])
    except Exception:
        # Startup failures are not allowed to initiate any physical actions.
        print("BlueGuard Buoy | FAULT | SOFTWARE_STARTUP_FAILURE")
        raise
