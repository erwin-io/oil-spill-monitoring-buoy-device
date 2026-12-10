# Device deployment

1. Disconnect pump and UV loads. Verify supply ratings, GPIO mapping and relay polarity.
2. Install ESP32-S3 MicroPython with PPP support, connect USB, install deployment requirements from tools/requirements-deploy.txt.
3. Run `python tools/deploy_firmware.py --dry-run`, then `upload-firmware.bat`. Verify file hashes. Old files on a previously flashed board are not removed by the manifest uploader; back up credentials and measurements, remove obsolete firmware files or perform a clean firmware install. Do not erase private data or unuploaded measurements without backup.
4. Run main.py once to create /blueguard-poc.json automatically if absent. SAFE_SETUP is expected until electrical checks are complete. Use the one-time commission_hardware helper described in POC_RUNTIME.md only with verified pump and UV relay polarities. Factory-provision HTTPS identity separately if uploading. Keep uploadEnabled false until API migration.
5. Power-cycle into the bench menu; use H for bounded diagnostics and B/C/P for calibration and testing. Verify serial output and relay timing without loads, then with rated loads and clean water. No phone or pairing required. Ctrl+C cancels the active operation and attempts to turn off both relays. Disconnect main power before servicing. Hardware fail-off for the pump and a light-tight UV enclosure are mandatory.
