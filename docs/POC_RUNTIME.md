# BlueGuard Buoy — AS7341 paired fluorescence POC

## Hardware
Protected 12 V nominal lithium-ion pack, battery-side fuse, DC-rated main switch, HW-688 5 V buck, UV constant-current driver (LM2596 voltage-only board is not sufficient on its own). Two 5 V relay modules with 3.3 V-compatible triggers and hardware fail-OFF bias. Pump rated 6 V: use rated supply or verified suitable replacement, never 12 V overdrive. Provide motor transient suppression. Verify modem carrier power and UART levels before applying power. Common ground as appropriate. Enclose UV source and disconnect power before service.

GPIO14 pump relay IN, GPIO13 UV relay IN, GPIO8 SDA, GPIO9 SCL, GPIO17 UART TX to modem RX, GPIO18 UART RX from modem TX, 115200 baud. AS7341 breakout VIN to 3V3 only if supported, GND to GND, INT/GPIO unused. Pairing button is not handled by this autonomous runtime. Relay contacts COM and NO switch each correctly rated load supply, NC unused. Confirm all physical pins before energizing.

## Commissioning
First boot creates /blueguard-poc.json with hardwareVerified false and both relay polarities unset. Older settings retain credentials but require recommissioning; uploads are disabled during migration. Corrupt settings are not overwritten. With loads disconnected and both relay polarities verified:
```python
from app.monitor import commission_hardware
commission_hardware(True, True)
```
True means active-low; False means active-high. Do not copy example blindly. Restart only after bench verification.

## Acquisition
In autonomous mode every 90 seconds: UV off, pump 30 s, pump off, settle 2 s, collect five dark spectra, UV on, stabilize 1 s, collect five lit spectra, UV off. Median per F1–F8 channel, signed lit minus dark values. AS7341 atime 29, astep 599, gain code 4, onboard LED off. These settings require calibration. The firmware attempts to disable both relays on errors; hardware fail-off and UV enclosure are mandatory. Fill and UV state are not independently sensed. No saturation or failed readings are accepted.

## Training and calibration
Use C to save /data/calibration_data.jsonl and copy it to the desktop; each line includes real ground-truth label NORMAL, PETROLEUM_OIL or INTERFERENCE and sampleGroup identifying an independent preparation. Include clean water, non-oil interferences and known oil samples at different concentrations, with manual cleaning and appropriate lab safety. Do not use UTI weights or synthetic samples as calibration evidence.
```shell
python -m pip install scikit-learn
python tools/train_edge_model.py labeled-samples.jsonl blueguard-random-forest.json
```
Group-held-out validation, 24 bounded trees, eight signed delta features. Export remains benchValidated false. Review independent validation, false positives/negatives and confidence cutoff before explicit bench approval. Copy approved model to /blueguard-random-forest.json and restart. Old AS7343 models are rejected. No model means INCONCLUSIVE. No ppm or guaranteed accuracy claims.

## Uplink
Existing LTE-first/Wi-Fi fallback, HTTPS identity, bounded 256-record flash queue and acknowledgments retained. Keep uploadEnabled false until API accepts schemaVersion 3: sensor AS7341, excitationMode PAIRED_UV, uvOn, uvOff, fluorescence, repeatCount, classification, qualityFlags and existing metadata. Preserve or archive old records without reinterpretation. API and mobile changes are outside this commit. Export queue before it fills; it does not silently overwrite records.

## USB bench terminal
After commissioning, default startup is a blocking USB serial menu with both outputs OFF. H reads AS7341 with UV OFF and optionally commands one relay for one second after explicit confirmation. It does not verify water flow or UV power. B records a full baseline acquisition to /data/baseline_data.jsonl; review dark and lit counts manually. C records 1–30 full production-equivalent acquisitions (default 30), each with five dark and five lit raw spectra plus medians, signed deltas and ground-truth metadata. Each row takes at least 33 seconds and uses a full pump cycle; 30 rows take at least 16.5 minutes plus sensor time. Use 1–3 rows for first bench checks. Use the same independent sample ID for technical repeats, distinct IDs only for truly independent preparations. P evaluates an unseen sample; unapproved candidate scores are displayed but classification remains INCONCLUSIVE. A enters autonomous monitoring after confirmation. Ctrl+C interrupts active commands and returns to menu; S is an idle menu stop, not an asynchronous emergency stop. Q exits to REPL. A can be entered once per boot because its uplink worker may still be shutting down after cancellation. Hardware power cutoff is required for emergencies. No bench mode starts uploads.

Canonical dataset is JSONL for direct training and raw spectrum retention. Copy /data/calibration_data.jsonl using mpremote or Thonny. Export readable CSV on the PC:
```shell
python tools/export_calibration_csv.py calibration_data.jsonl calibration_data.csv
python tools/train_edge_model.py calibration_data.jsonl blueguard-random-forest.json
```
Each dataset file is limited to 2 MiB and never silently overwritten. Archive before it fills; back up before flashing. For unattended field boot only, after successful physical validation and independent model approval, set bootMode to autonomous in /blueguard-poc.json (preserve other settings); remove that field to restore menu boot. Keep uploadEnabled false until API schema 3 support exists.
