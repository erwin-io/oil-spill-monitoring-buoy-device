# BlueGuard Buoy — device-first AS7341 POC

## Hardware
Protected nominal 12 V lithium-ion pack → suitably rated fuse near battery → DC-rated main switch → distribution. HW-688 5 V buck supplies compatible loads. LM2596 is a voltage regulator, not a bare 3 W UV LED constant-current driver: provide rated current driver and heatsink. No solar or boosters. Use rated pump voltage (6 V; 5 V only if verified flow is sufficient), never 12 V overdrive. Verify modem carrier input and peak current, common reference, UART/I2C voltage levels, relay input compatibility, DC contact ratings, fail-OFF bias and suppression. UV enclosure is mandatory. UV driver input connects to an appropriately rated switched supply downstream of the main switch; no GPIO or UV relay. Verify driver current, heatsink and enclosure for continuous operation even when firmware stops or pump is idle. Cut main power before opening chamber; software cannot extinguish UV.

Provisional pins retained from prior firmware: GPIO14 pump relay, GPIO8 SDA, GPIO9 SCL, GPIO17 UART TX, GPIO18 UART RX. Confirm physical wiring. Relay COM/NO switches the correctly rated pump, NC unused. Button may be ordinary board reset per board instructions, never pairing.

## Boot
With loads disconnected, verify pump relay polarity and continuous UV electrical/thermal safety and run:
```python
from app.monitor import commission_hardware
commission_hardware(True)
```
True means verified active-low; use False for verified active-high. Hardware revision 6 requires commissioning only if not already verified. V7 optical-only migration retains verified polarity, credentials and bootMode, and disables upload until schema 7 is supported. After commissioning, every power-on starts monitoring without a mobile user or serial menu. Hardware fail-off is essential before firmware initializes GPIOs.

## Cycle
UV continuously ON whenever main power is ON. 0–30 s pump ON, fill/flush only; five UV-on spectra nominally at 30, 36, 42, 48 and 54 s during flow; pump OFF at 60 s; 60–90 s classify/persist/rest, no spectra. Reject readings taking over 1500 ms or ending at/after 59 s, invalid or saturated spectra. Pump commanded OFF on any exit; UV is unaffected. Network runs on a separate worker. Target 40 records/hour, not a hard real-time guarantee. No level sensor: verify 30 s fill time and pump flow at minimum battery voltage. AS7341 gain code 9 (256×), ATIME 119, ASTEP 599, two SMUX groups F1–F4 and F5–F8. Each integration is 200.16 ms; bench diagnostic measured ~590 ms per full spectrum. Under-flow timing and saturation need revalidation. Onboard LED off. The device ID register 0x92 is checked with mask 0xFC against 0x24.

## Calibration and Random Forest
For controlled bench use only, set bootMode to calibration in /blueguard-poc.json, restart and use B (reference), C (labeled dataset), P (prediction), H (diagnostics), Q (quit). Remove bootMode and reboot for automatic operation. Collect independent preparations for NORMAL, PETROLEUM_OIL and INTERFERENCE. Technical repeats share sampleGroup. C uses full production-equivalent UV-on spectra and 90 s timing, default 3 rows (max 30). Rinse manually and verify fill, optical geometry, UV rejection, gain and saturation. Clean-water references use the same continuous illumination, not fabricated UV-off deltas. No automatic learning from unknown seawater.
```shell
python -m pip install scikit-learn
python tools/export_calibration_csv.py calibration_as7341_v7.jsonl calibration.csv
python tools/train_edge_model.py calibration_as7341_v7.jsonl blueguard-random-forest-v7.json
```
Schema 7 model uses eight median UV-on count features (F1–F8), 24 bounded trees, group-held-out evaluation. Export starts benchValidated=false; only approve after independent real bench validation. Copy approved model to /blueguard-random-forest-v7.json. The V6 pilot (12 records) showed overlapping classes; archive it unchanged. V7 requires new independent labeled preparations and matched clean-water controls. UV-off diagnostic skipped by owner; UV-dependent fluorescence and petroleum discrimination remain unverified. Never circulate fuel through unverified hardware. Older models and mismatched profiles are rejected; absent/unapproved model yields INCONCLUSIVE. No ppm or accuracy claim.

## Uplink
Always-on password-protected AP form (usually 192.168.4.1) and STA; saved Wi-Fi is preferred when connected, with A7670C LTE/PPP fallback. No Wi-Fi setup blocks sensing. Confirm Smart APN and modem power. Verified HTTPS, factory identity, device ID and secret key; QR contains only public ID. One POST /api/v1/device/optical-measurements per record; server must deduplicate measurementId and acknowledge durable writes with 200/201. Payload schemaVersion 7 includes sensor, excitationMode, opticalProfile (gainCode=9, atime=119, astep=599), uvOn, repeatCount, classification, qualityFlags, measurementId, measuredAt (nullable), bootId and uptimeTicksMs. Keep uploadEnabled=false until API supports this. New flash queue /measurements-v7 holds 256 records (~6.4h); full queue reports errors, never silently overwrites. Archive legacy /measurements, /measurements-v4, /measurements-v5, /measurements-v6 and old datasets/model separately; no schema reinterpretation. Firestore and Pusher fanout belong to API; users do not increase device uploads.

## Deployment
Run offline tests and manifest dry-run. Back up old measurements and credentials before deployment. Do not flash until ratings and relay polarity confirmed. No device hardware test or cloud integration is implied by desktop tests.

## Live serial demonstration
From calibration mode select A and confirm safe continuous operation. The autonomous worker prints AP active/portal/IP, STA active/connected/IP and link route on changes. Each completed measurement prints a readable live detection block with the candidate prediction, model score, validation status, quality flags and the last network snapshot. Link status is not proof of internet or API reachability; upload remains disabled. An unapproved forest never assigns an official oil classification or alert. Ctrl+C stops sampling; in calibration menu the network remains running. Q exits the menu and requests network shutdown. Cut main power to extinguish UV.

Wi-Fi recovery policy: keep AP and STA active even after connecting. Retry saved STA credentials every 30 seconds while disconnected or immediately after a new submission. Use Wi-Fi when associated; attempt LTE once per outage after a 30-second saved-Wi-Fi grace period, or immediately if no saved credentials. LTE failure does not disable either interface. A restart reattempts LTE. The synchronous modem attempt can temporarily delay portal responses. Network failures report operation and numeric errno only, never credentials. Optical sampling and local storage remain independent.

## Manual flush
Stop autonomous monitoring with Ctrl+C, then select F in calibration menu. Confirm a safe setup with fresh water, separate waste, rated primed pump, UV physically disconnected with power off, and no combustible fuel hazard. The pump runs for 60 seconds and stops automatically or on Ctrl+C. No sensor initialization, inference, dataset or queue writes. UV is not software controlled. A timed rinse alone does not verify the water path is clean. Select A again after flushing; the existing network worker is reused.

Live serial output now uses a readable block instead of measurement JSON: OIL: YES/NO/UNKNOWN, model score, explicit experimental status (or validated classification for an approved model), F1–F8, AP/STA/route, upload configuration, local save status and measurement ID. YES/NO are experimental candidate labels until validated; UNKNOWN is used for missing predictions or interference. Local storage failures are reported separately so inference remains visible even with a full queue. Stored schema and alert policy are unchanged.

Both A and P display the primary candidate as OIL: YES or OIL: NO. Missing or interference predictions display UNKNOWN. The unvalidated candidate display explicitly states NOT VALIDATED rather than showing a second contradictory result line. Official stored classification remains INCONCLUSIVE for unapproved models; neither classification nor alert gates have changed.

## Always-on networking
After verified commissioning, calibration-mode boot starts a single network worker before waiting for COMMAND. AP remains password-protected and its setup HTTP listener is bound to the AP IP only; STA stays active and reconnects with saved credentials. All menu operations reuse this worker; Ctrl+C returns to menu without disabling network. Q explicitly exits the menu and requests shutdown, and a reset/power-off ends the session. No pump or sampling starts merely because Wi-Fi connects. Both radios consume additional standby power. Cloud upload remains disabled until V7 API integration.
