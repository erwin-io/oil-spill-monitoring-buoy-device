# Device deployment

1. Disconnect pump and UV loads. Verify electrical supply, GPIO map and both relay polarities.
2. Install ESP32-S3 MicroPython with PPP support. Install tools/requirements-deploy.txt on desktop.
3. Run `python tools/deploy_firmware.py --dry-run`, then `upload-firmware.bat`. Manifest uploader does not erase obsolete board files; back up private settings and data, remove obsolete AS7341 modules or clean-install and restore necessary private data.
4. First boot creates /blueguard-poc.json. SAFE_SETUP is expected until one-time commissioning with both relay polarities. See POC_RUNTIME.md. Keep cloud upload disabled pending API schema 4.
5. Reboot: automatic monitoring is default. Optional bootMode=calibration enables USB bench tools. Verify timing with loads disconnected and then rated hardware and clean water. Ctrl+C attempts both outputs OFF; cut main power for emergency.
