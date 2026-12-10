# BlueGuard Buoy — autonomous POC

ESP32-S3 / MicroPython, AS7343, one water pump, one continuously powered UV LED (no UV GPIO), A7670C LTE with Wi-Fi fallback. No mobile pairing, ownership lifecycle, solar charging, or dependency on a mobile app. The hardware is battery powered. Device identity and HTTPS credentials authenticate telemetry, not users.

## Run
- Verify hardware and relay polarity before applying power. See [POC guide](docs/POC_RUNTIME.md).
- Install firmware with `upload-firmware.bat` (or `python tools/deploy_firmware.py --dry-run` for manifest only).
- First run creates a safe local configuration automatically. Verify relay polarity and commission once using the guide. Subsequent power-ons sample autonomously every 90 seconds.
- Run offline tests: `python -m unittest discover -s tests -v`.

## Structure
`main.py` starts `app/monitor.py`; `app/sampling.py` owns optical timing; `drivers/` contains AS7343 and LTE drivers; `services/` contains local storage, verified HTTPS, Wi-Fi and uplink; `tools/` contains deployment and factory credentials. No old pairing runtime or AS7341 model is included. AS7343 Random Forest inference and desktop training are available; no trained model is bundled. See the POC guide.

API/app migration is deferred. Optical upload is disabled until the new ingestion endpoint is available. No validated oil classification or hardware readiness is claimed.
