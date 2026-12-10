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
Every 90 seconds: UV off, pump 30 s, pump off, settle 2 s, collect five dark spectra, UV on, stabilize 1 s, collect five lit spectra, UV off. Median per F1–F8 channel, signed lit minus dark values. AS7341 atime 29, astep 599, gain code 4, onboard LED off. These settings require calibration. The firmware attempts to disable both relays on errors; hardware fail-off and UV enclosure are mandatory. Fill and UV state are not independently sensed. No saturation or failed readings are accepted.

## Training and calibration
Copy saved JSON records from /measurements to a desktop JSONL file; each line must include real ground-truth label NORMAL, PETROLEUM_OIL or INTERFERENCE and sampleGroup identifying an independent preparation. Include clean water, non-oil interferences and known oil samples at different concentrations, with manual cleaning and appropriate lab safety. Do not use UTI weights or synthetic samples as calibration evidence.
```shell
python -m pip install scikit-learn
python tools/train_edge_model.py labeled-samples.jsonl blueguard-random-forest.json
```
Group-held-out validation, 24 bounded trees, eight signed delta features. Export remains benchValidated false. Review independent validation, false positives/negatives and confidence cutoff before explicit bench approval. Copy approved model to /blueguard-random-forest.json and restart. Old AS7343 models are rejected. No model means INCONCLUSIVE. No ppm or guaranteed accuracy claims.

## Uplink
Existing LTE-first/Wi-Fi fallback, HTTPS identity, bounded 256-record flash queue and acknowledgments retained. Keep uploadEnabled false until API accepts schemaVersion 3: sensor AS7341, excitationMode PAIRED_UV, uvOn, uvOff, fluorescence, repeatCount, classification, qualityFlags and existing metadata. Preserve or archive old records without reinterpretation. API and mobile changes are outside this commit. Export queue before it fills; it does not silently overwrite records.
