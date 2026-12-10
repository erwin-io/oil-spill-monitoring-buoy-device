# BlueGuard Buoy — autonomous POC

ESP32-S3 / MicroPython, AS7341, two independent relays, 12 V protected battery, A7670C LTE and Wi-Fi fallback. No pairing, ownership, solar, or mobile dependency.

- Verify electrical ratings, both relay polarities and GPIO mapping with loads disconnected. See [POC guide](docs/POC_RUNTIME.md).
- Deploy with `upload-firmware.bat` or inspect with `python tools/deploy_firmware.py --dry-run`.
- One-time hardware commissioning is required; subsequent boots automatically acquire one paired spectrum record every 90 seconds. Optional explicit `bootMode: calibration` enables the bench terminal.
- Offline tests: `python -m unittest discover -s tests -v`.
- Random Forest uses eight AS7341 signed dark-subtracted visible channels F1–F8. No real trained model is bundled. Collect labeled data, train and validate independently.
- API/mobile migration is deferred: keep uploads disabled until schemaVersion 5 is supported. No physical readiness or accuracy claim.
