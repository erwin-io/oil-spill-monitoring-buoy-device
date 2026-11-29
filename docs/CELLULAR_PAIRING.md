# BlueGuard QR v3 firmware and LTE pairing

Status: software implementation staged. Offline tests exercise the actual `services/cloud_pairing.py` state machine with simulated GPIO and local HTTP. Real ESP32-S3, A7670C, Firebase, TLS and native scanner acceptance remain pending. The wire contract is in the API repository's `docs/QR_V3_DEVICE_PAIRING_CONTRACT.md`.

## Factory setup

An authorized operator registers the device with the API and stores the returned permanent device key separately from the private QR label. `tools/factory_provision.py` writes factory identity, API host/CA and offline setup label/APN. It requires `--apn` and `--label`; the customer AP and local portal are removed. Factory secrets and generated device storage files are excluded from firmware deployment and Git. Protect MicroPython flash with a reviewed secure boot, encryption and reprovisioning process before production.

## Physical sequence

- A distinct active-low RESET input (proposed GPIO41) is debounced. Firmware requests a five-minute pairing window over verified HTTPS. It never erases ownership or opens a pairing window on boot/reboot.
- The phone scans a private QR v3 label and creates an authenticated intent. The public device ID alone is insufficient.
- A distinct active-low PAIR input (proposed GPIO15) obtains and confirms a server nonce. Firmware checks protocol, identity, correlation IDs, expiry and HTTP status before showing `CONFIRMED`.
- A lost confirmation response remains `UNVERIFIED`; the server's ownership document is authoritative. No remote endpoint triggers a physical input.
- Normal telemetry, sensors, UV/actuator safety and modem operations remain independent of the pairing state machine.

UART1 proposed GPIO17 TX / GPIO18 RX, modem PWRKEY proposed GPIO47 and RESET/PAIR pins must be verified against actual wiring. Do not directly drive a raw modem PWRKEY from GPIO47. Validate APN, PPP, UTC synchronization, certificate chain and hostname rejection, rate limiting, physical debounce, and secure storage on board. Never energize unknown LED, pump or UV pins during pairing tests.

Run `py -3 -m unittest discover -s tests -v` for firmware regression. Run the sibling API repository's `run-pairing-tests.cmd` for offline browser/API/simulator acceptance. These checks do not establish real hardware or Firestore transaction behavior.
