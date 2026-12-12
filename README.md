# BlueGuard Buoy — autonomous POC

ESP32-S3 / MicroPython, AS7341, one pump relay, hardware-powered continuous UV, 12 V protected battery, A7670C LTE or explicitly selected Wi-Fi STA. No pairing, ownership, solar, or mobile dependency.

- Verify electrical ratings, pump relay polarity and continuous UV thermal safety and GPIO mapping with loads disconnected. See [POC guide](docs/POC_RUNTIME.md).
- Deploy with `upload-firmware.bat` or inspect with `python tools/deploy_firmware.py --dry-run`.
- One-time hardware commissioning is required; subsequent boots automatically acquire one UV-on spectrum record every 90 seconds. Optional explicit `bootMode: calibration` enables the bench terminal.
- Offline tests: `python -m unittest discover -s tests -v`.
- V7 uses fixed 256× gain and 200.16 ms per SMUX group; V6 records/models remain separate. Random Forest uses eight AS7341 median UV-on visible channels F1–F8. No real trained model is bundled. Collect labeled data, train and validate independently.
- Cloud uploads require existing factory identity, trusted CA and an explicitly enabled upload setting. LTE is the default for existing settings. Wi-Fi STA is an explicit persistent selection, never an automatic fallback. No physical readiness or accuracy claim.
