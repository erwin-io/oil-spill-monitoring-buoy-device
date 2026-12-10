# Autonomous BlueGuard POC — device phase

This is the new on-device startup path; prior Module D and pairing code is retained temporarily for legacy desktop tests and is not invoked on normal boot. No app, account, reset/pair action, or network is required for sampling. Do not deploy before verifying relay polarity, pin assignments, supply ratings and optical hardware. This is a bench candidate, not validated oil detection.

## Power and optics
12 V nominal protected Li-ion pack, pack-rated fuse near battery positive, main switch, suitably rated main buck to actual board/modem voltage, separate constant-current UV driver (buck alone is not a current limiter). Pump must be operated at its rated 6 V unless manufacturer approves otherwise; no 12 V overdrive. No solar charger or boosts in POC. Verify buck headroom at minimum pack voltage, current surge, common ground, flyback protection, relay boot fail-off and optical shielding. GPIO4 pump, GPIO21 UV, I2C SDA8/SCL9 and modem UART TX17/RX18 are provisional existing pin candidates. Do not flash active hardware until confirmed.

AS7343 faces horizontally, UV LED upwards, nominal 90 degrees. Fixed dark chamber, verified 365 nm transmission and emission rejection. 0–30 s pump only, 30–60 s pump + paired UV-OFF/UV-ON every 5 s, 60–90 s rest. No measurements after pump stops. Validate fill time at minimum battery/flow with actual hose and outlet; currently there is no fill sensor and all records are flagged. Clean-water baseline must be measured separately, never auto-learn unknown water. Manual rinse between trials. Old AS7341 model is not reusable. Classification remains INCONCLUSIVE pending physical calibration and validated AS7343 model.

## Local factory setup
Create /blueguard-poc.json on device only, not Git. Example (replace placeholders, verify pins and polarity first):
```json
{"hardwareVerified":false,"pumpActiveLow":true,"uvActiveLow":true,"apName":"BlueGuard-DEVICE","apPassword":"REPLACE-UNIQUE-PASSWORD","apn":"internet","uploadEnabled":false}
```
Once checked, set hardwareVerified true. AP password must be unique, at least 12 chars. The existing TLS profile /blueguard-cloud.json and factory device identity remain required for uploading; neither is exposed by QR. LTE first, saved Wi-Fi STA fallback, AP setup at its AP IP (typically 192.168.4.1); AP only on fallback, may remain available on Wi-Fi route for configuration. TLS still verified. Uplink worker isolated from sampling; verify MicroPython thread and Wi-Fi/PPP behavior on ESP32-S3. If both fail, queue up to 256 raw optical records in internal flash; full queue raises an explicit error. Transfer and clear accepted records before extended offline tests. No invented timestamps: null if RTC invalid, boot ID and monotonic tick retained. Device-generated measurement ID supports idempotent ingestion.

## Future API contract (not deployed)
POST /api/v1/device/optical-measurements, X-Device-ID and X-Device-Key; body schemaVersion 1, measurementId, measuredAt nullable, bootId, uptimeTicksMs, sensor, uvOff, uvOn, fluorescence (signed), repeatCount, classification, qualityFlags. Accept and persist atomically, return 200/201 after durable write, dedup by deviceId + measurementId. Enable uploadEnabled only after API supports this contract. No old AS7341 endpoint compatibility fiction. Do not send public QR secrets. One device event via Pusher after persistence, all subscribed authenticated users receive same hint; REST/Firestore remains authoritative. API/app are next phase; no changes yet. Login with Google/Firebase retained. QR contains public device ID only; save/remove subscription, no ownership or device control.

## Tests
python -m unittest tests.test_sampling_poc -v
python tools/deploy_firmware.py --dry-run
Physical acceptance: verify current and polarity; record pump and UV timing, flow stability and dry-cell prevention, repeated clean-water runs and known oil/interference samples, LTE failure and STA recovery, offline/reboot/duplicate delivery, simultaneous app subscribers. No accuracy or field readiness claims until evidence exists.
