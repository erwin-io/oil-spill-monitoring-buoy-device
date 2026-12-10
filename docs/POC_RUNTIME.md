# BlueGuard Buoy — device-first AS7343 POC

## Hardware
Protected nominal 12 V lithium-ion pack → suitably rated fuse near battery → DC-rated main switch → distribution. HW-688 5 V buck supplies compatible loads. LM2596 is a voltage regulator, not a bare 3 W UV LED constant-current driver: provide rated current driver and heatsink. No solar or boosters. Use rated pump voltage (6 V; 5 V only if verified flow is sufficient), never 12 V overdrive. Verify modem carrier input and peak current, common reference, UART/I2C voltage levels, relay input compatibility, DC contact ratings, fail-OFF bias and suppression. UV enclosure is mandatory.

Provisional pins retained from prior firmware: GPIO14 pump relay, GPIO13 UV relay, GPIO8 SDA, GPIO9 SCL, GPIO17 UART TX, GPIO18 UART RX. Confirm physical wiring. Relay COM/NO switch each correctly rated load, NC unused. Button may be ordinary board reset per board instructions, never pairing.

## Boot
With loads disconnected, verify both relay polarities and run:
```python
from app.monitor import commission_hardware
commission_hardware(True, True)
```
True means verified active-low; use False for verified active-high. Hardware revision 4 forces recommissioning, preserves AP credentials and disables upload on migration. After commissioning, every power-on starts monitoring without a mobile user or serial menu. Hardware fail-off is essential before firmware initializes GPIOs.

## Cycle
0–30 s pump ON UV OFF, no readings; 30–37 s five dark spectra; 37–39 s UV stabilization; 39–59 s five lit spectra; 59–60 s UV OFF, pump ON; 60–90 s pump OFF, classify/persist/rest. Reads are bounded and rejected if late, invalid or saturated. Both outputs commanded OFF on any exit. Network runs on a separate worker. Target 40 records/hour, not a hard real-time guarantee. No level sensor: verify 30 s fill time and pump flow at minimum battery voltage. AS7343 gain code 5, ATIME 29, ASTEP 599, 18-slot auto-SMUX; validate on physical sensor, do not rename as 18 unique wavelengths.

## Calibration and Random Forest
For controlled bench use only, set bootMode to calibration in /blueguard-poc.json, restart and use B (reference), C (labeled dataset), P (prediction), H (diagnostics), Q (quit). Remove bootMode and reboot for automatic operation. Collect independent preparations for NORMAL, PETROLEUM_OIL and INTERFERENCE. Technical repeats share sampleGroup. C uses full production-equivalent paired spectra and 90 s timing, default 3 rows (max 30). Rinse manually and verify fill, optical geometry, UV rejection, gain and saturation. No automatic learning from unknown seawater.
```shell
python -m pip install scikit-learn
python tools/export_calibration_csv.py calibration_as7343_v4.jsonl calibration.csv
python tools/train_edge_model.py calibration_as7343_v4.jsonl blueguard-random-forest.json
```
Schema 4 model uses 18 signed delta features, 24 bounded trees, group-held-out evaluation. Export starts benchValidated=false; only approve after independent real bench validation. Copy approved model to /blueguard-random-forest.json. Older models are rejected; absent/unapproved model yields INCONCLUSIVE. No ppm or accuracy claim.

## Uplink
A7670C LTE/PPP first; saved Wi-Fi STA fallback; password-protected local AP form (usually 192.168.4.1) while disconnected. No Wi-Fi setup blocks sensing. Confirm Smart APN and modem power. Verified HTTPS, factory identity, device ID and secret key; QR contains only public ID. One POST /api/v1/device/optical-measurements per record; server must deduplicate measurementId and acknowledge durable writes with 200/201. Payload schemaVersion 4 includes sensor, excitationMode, uvOn, uvOff, fluorescence, repeatCount, classification, qualityFlags, measurementId, measuredAt (nullable), bootId and uptimeTicksMs. Keep uploadEnabled=false until API supports this. New flash queue /measurements-v4 holds 256 records (~6.4h); full queue reports errors, never silently overwrites. Archive legacy /measurements and old datasets/model separately; no schema reinterpretation. Firestore and Pusher fanout belong to API; users do not increase device uploads.

## Deployment
Run offline tests and manifest dry-run. Back up old measurements and credentials before deployment. Do not flash until ratings and relay polarity confirmed. No device hardware test or cloud integration is implied by desktop tests.
