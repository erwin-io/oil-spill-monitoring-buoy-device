# Device deployment

1. Disconnect pump and UV loads. Verify electrical supply, GPIO map and pump relay polarity and continuous UV safety.
2. Install ESP32-S3 MicroPython with PPP support. Install tools/requirements-deploy.txt on desktop.
3. Run `python tools/deploy_firmware.py --dry-run`, then `upload-firmware.bat`. Manifest uploader does not erase obsolete board files; back up private settings and data, remove obsolete AS7343 module or clean-install and restore necessary private data.
4. First boot creates /blueguard-poc.json. SAFE_SETUP is expected until one-time commissioning with pump relay polarity and continuous UV safety. Existing verified hardware revision 6 commissioning and calibration mode survive V7 optical migration. Archive V6 data; V7 files are separate. See POC_RUNTIME.md. Keep cloud upload disabled pending API schema 7.
5. Reboot: automatic monitoring is default. Optional bootMode=calibration enables USB bench tools. Verify timing with loads disconnected and then rated hardware and clean water. Ctrl+C attempts pump OFF only; cut main power to extinguish UV or for emergency.
