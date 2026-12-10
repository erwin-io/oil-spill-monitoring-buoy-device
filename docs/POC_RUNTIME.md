# BlueGuard Buoy — revised device specification (11 December 2026)

## Power and optical hardware
Protected 12 V nominal lithium-ion battery; inline 5 A fuse candidate near pack positive, DC SPST main switch; HW-688 main buck to 5 V (verify output/current); LM2596 adjustable rail for UV driver input if appropriate. No solar/BMS charging circuit or boost converter. Use a charger matched to the protected pack. Pump is rated 6 V: 5 V may be acceptable if verified to fill the cell; 12 V overdrive is not approved. A regulated 6 V supply or correctly rated replacement pump is needed if 5 V flow is insufficient. UV 3 W requires a rated constant-current driver, not only a voltage buck. ESP32 and A7670C carrier input ratings and surge current must be checked; never feed a bare modem 5 V. Confirm relay 3.3 V logic compatibility, fail-OFF bias and flyback suppression. Confirm fuse/wiring current and DC ratings. Common ground as required.

Provisional GPIO: pump relay 4, UV relay 21, AS7343 SDA 8/SCL 9, A7670C UART1 TX17/RX18 at 115200. The momentary button may be connected to EN for ordinary reset if the board supports it; no pairing button. Verify pins and levels before enabling. AS7343 observes the cuvette side horizontally, UV points upward, approximately 90 degrees. Confirm quartz/UV transmission, emission filter, light-tight housing and full cell. No automatic cleaning, dosing, wash pump or valves in device scope; manual rinse between test samples. Treatment filter, if retained separately, is not part of the measured raw-water path.

## Cycle
0–30 s pump only; no readings. 30–60 s pump continues; six target UV-OFF/UV-ON pairs every 5 s with 200 ms dark and 250 ms excitation settling, sensor timeout margin. 60–90 s pump and UV OFF; store result and wait. Repeats automatically regardless of connectivity. Actual fill time and bubbles must be checked at low battery voltage; there is no fill sensor. Failed or saturated spectra must not be treated as oil readings. Paired background subtraction and median signed channel differences are not clean-water calibration. Bench-calibrate with independently verified clean water and known oils/interferences under identical optical settings; do not reuse AS7341 model. Random Forest inference and training support are restored for AS7343. Classification remains INCONCLUSIVE until a compatible model is trained on real labeled samples and independently bench-approved. No ppm or accuracy claims.

## Configuration
First boot automatically creates /blueguard-poc.json on device flash, with hardwareVerified false, relay polarities null, unique random AP credentials, example APN internet and uploadEnabled false. It prints SAFE_SETUP and returns to the REPL without initializing hardware. Existing configuration is preserved; corrupt or inaccessible files are not silently replaced. Never commit the generated file.

After electrical checks with actuator loads disconnected, run in the Thonny Shell:
```python
from app.monitor import commission_hardware
# Example ONLY if both relay inputs have been physically verified active-low:
commission_hardware(True, True)
```
Use False for a verified active-high relay. This saves the configuration without energizing outputs. Restart after safe bench setup. Future boots start automatically; no phone/user pairing required. Read AP credentials locally from the JSON in Thonny when needed; do not share them. Confirm APN with SIM provider. Factory provisioning tool installs backend-issued device identity, HTTPS hostname and CA; retain private files. QR contains public device ID only. Keep uploadEnabled false until the API supports optical measurements.

## Uplink and persistence
A separate worker attempts LTE first; on failure saved Wi-Fi STA and password-protected local AP form at AP IP (typically 192.168.4.1). AP closes on successful connection; stable Wi-Fi is kept until failure. It is not a pairing portal. The AP password protects local HTTP configuration; never place the upload key or user credentials in this form. A connected interface does not by itself prove internet reachability; exceptions trigger recovery. TLS certificate verification is mandatory. The bounded flash queue retains up to 256 records (~6.4 hours at 90 s); full queue raises explicit error, does not silently overwrite. Record time may be null until RTC is synced; boot ID and ticks retained. Upload enabled only once API is implemented and credentials verified. Test thread isolation, PPP recovery and Wi-Fi routing on actual board.

## Future API / mobile
POST /api/v1/device/optical-measurements, X-Device-ID, X-Device-Key. JSON: schemaVersion, measurementId, measuredAt nullable, bootId, uptimeTicksMs, sensor, uvOff, uvOn, fluorescence (signed), repeatCount, classification, qualityFlags. Preserve native AS7343 18 slots; deduplicate by deviceId + measurementId and return 200/201 only after durable persistence. One device-wide Pusher event after new commit, not one request per viewer; authenticated clients recover missed updates via API/Firestore. QR add/remove is a user subscription, not ownership; keep Firebase/Google login and read-only monitoring. No mobile controls for relays or identity secrets. API/app changes deferred.

## Verification
Offline unit tests and deployment manifest; physical relay timing and fail-off, rated supply, cuvette fill, dark/clean/known oil controls, offline/reboot, LTE failure and Wi-Fi AP/STA, TLS rejection and recovery, API dedup and concurrent app subscribers. Do not flash live actuators until bench verification.

## AS7343 Random Forest
The on-device feature vector is the 18 signed median UV-ON minus UV-OFF slots in native driver order. No synthetic training data or AS7341 model is supplied. Collect labeled JSONL on the desktop: each line contains the saved record, a ground-truth label NORMAL, PETROLEUM_OIL or INTERFERENCE, and sampleGroup identifying an independent sample preparation. Do not group repeated cycles as independent samples. Install scikit-learn in a desktop environment and run:

```shell
python -m pip install scikit-learn
python tools/train_edge_model.py labeled-samples.jsonl blueguard-random-forest.json
```

The trainer uses a group-held-out split, reports metrics, exports a bounded 24-tree forest, and leaves benchValidated false. Review results on additional independent trials, confirm full cell and optical settings, assess interferences and false positives, and establish a suitable confidence cutoff before explicit bench approval of the model. The 0.8 default is provisional, not a calibrated probability. Copy an approved model to /blueguard-random-forest.json on device flash and restart. Model files are not bundled or uploaded by the firmware manifest. Without an approved model the device still records fluorescence and reports INCONCLUSIVE. Even approved results are screening classifications, not confirmed spills. FILL_NOT_VERIFIED remains because there is no physical fill sensor.
