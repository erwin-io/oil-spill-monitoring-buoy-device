# Device deployment

1. Disconnect pump and UV loads. Verify supply ratings, GPIO mapping and relay polarity.
2. Install ESP32-S3 MicroPython with PPP support, connect USB, install deployment requirements from tools/requirements-deploy.txt.
3. Run `python tools/deploy_firmware.py --dry-run`, then `upload-firmware.bat`. Verify file hashes. Old files on a previously flashed board are not removed by the manifest uploader; back up credentials and measurements, remove obsolete firmware files or perform a clean firmware install. Do not erase private data or unuploaded measurements without backup.
4. Use Thonny or mpremote to create /blueguard-poc.json as described in POC_RUNTIME.md. Factory-provision HTTPS identity separately if uploading. Set hardwareVerified true only after electrical checks. Keep uploadEnabled false until API migration.
5. Power-cycle; verify serial output and relay timing without loads, then with rated loads and clean water. No phone or pairing required. Ctrl+C stops the main runtime and turns off relays; hardware fail-off is still mandatory.
