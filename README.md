# BlueGuard Buoy — autonomous POC

ESP32-S3 / MicroPython, AS7343, two independent relays, 12 V protected battery, A7670C LTE and Wi-Fi fallback. No pairing, ownership, solar, or mobile dependency.

- Verify electrical ratings, both relay polarities and GPIO mapping with loads disconnected. See [POC guide](docs/POC_RUNTIME.md).
- Deploy with `upload-firmware.bat` or inspect with `python tools/deploy_firmware.py --dry-run`.
- One-time hardware commissioning is required; subsequent boots automatically acquire one paired spectrum record every 90 seconds. Optional explicit `bootMode: calibration` enables the bench terminal.
- Offline tests: `python -m unittest discover -s tests -v`.
- Random Forest uses 18 AS7343 signed dark-subtracted readout slots. No real trained model is bundled. Collect labeled data, train and validate independently.
- API/mobile migration is deferred: keep uploads disabled until schemaVersion 4 is supported. No physical readiness or accuracy claim.
