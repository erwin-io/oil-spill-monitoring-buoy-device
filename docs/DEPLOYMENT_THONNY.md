# Device deployment

1. Disconnect pump and UV loads. Verify electrical supply, GPIO map and pump relay polarity and continuous UV safety.
2. Install ESP32-S3 MicroPython with PPP support. Install tools/requirements-deploy.txt on desktop.
3. Run `python tools/deploy_firmware.py --dry-run`, then `upload-firmware.bat`. Manifest uploader does not erase obsolete board files; back up private settings and data, remove obsolete AS7343 module or clean-install and restore necessary private data.
4. First boot creates /blueguard-poc.json. SAFE_SETUP is expected until one-time commissioning with pump relay polarity and continuous UV safety. Existing verified hardware revision 6 commissioning and calibration mode survive V7 optical migration. Archive V6 data; V7 files are separate. See POC_RUNTIME.md. Keep existing upload setting; enable only after verifying the deployed API, identity and TLS profile.
5. Reboot: automatic monitoring is default. Optional bootMode=calibration enables USB bench tools. Verify timing with loads disconnected and then rated hardware and clean water. Ctrl+C attempts pump OFF only; cut main power to extinguish UV or for emergency.

LTE-first: connect verified modem RX/TX and power before boot. Run upload-firmware.bat from main (it pulls automatically). Observe serial Network status, LTE_CONNECTING, LTE LINK_UP, RTC sync and Cloud upload accepted 200/201 via LTE. Physical validation is required. Do not change calibration, identity or TLS files.

Current policy: default LTE only, no automatic Wi-Fi failover. Save explicit LTE/WIFI mode on the local portal and safely restart to apply. Sampling and queue writes continue offline. Bounded modem attempts retry indefinitely; no overall registration deadline.
