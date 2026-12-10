# BlueGuard Buoy — autonomous POC

ESP32-S3 / MicroPython, AS7341, two independent 5 V relay modules for pump and UV excitation, A7670C LTE with Wi-Fi fallback. Protected lithium-ion battery; no solar circuit. No mobile pairing or ownership lifecycle in this POC. Device identity authenticates telemetry.

## Run
- Verify hardware and both relay polarities with loads disconnected. See [POC guide](docs/POC_RUNTIME.md).
- Install with `upload-firmware.bat` or inspect the manifest with `python tools/deploy_firmware.py --dry-run`.
- First boot and migration require fresh commissioning; subsequent boots default to the USB bench menu (B/C/P/A/S/H/Q). Set bootMode to autonomous only for validated field deployment.
- Offline tests: `python -m unittest discover -s tests -v`.

AS7341 driver and SMUX configuration adapted from erwin-io/uti-strip-scanner, retaining upstream MIT notices. Random Forest uses eight dark-subtracted channels; no trained model bundled. Collect real labeled records in C mode (JSONL, with desktop CSV export) before training. API/app migration is deferred; keep uploads disabled until schema 3 is supported. No validated oil classification or physical readiness is claimed.
