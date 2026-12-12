"""Verified-at-installation pin candidates and fixed POC timing."""
PUMP_PIN = 14
I2C_SDA = 8
I2C_SCL = 9
A7670C_CONFIG = {"uart_id": 1, "tx_pin": 17, "rx_pin": 18, "baudrate": 115200}
# Probe host UART only; never persist a modem baud-rate change.
A7670C_PROBE_BAUDS = (115200, 9600, 57600, 38400, 19200)

# Every training row and production prediction uses the same five-spectrum median.
SPECTRAL_REPEATS = 5
DEFAULT_RECORD_COUNT = 3
MAX_RECORD_COUNT = 30

# Fixed V7 optical profile; hardware revision remains 6.
MEASUREMENT_SCHEMA = 7
AS7341_GAIN_CODE = 9
AS7341_ATIME = 119
AS7341_ASTEP = 599

def optical_profile():
    return {"gainCode": AS7341_GAIN_CODE, "atime": AS7341_ATIME, "astep": AS7341_ASTEP}

# Explicit persistent connectivity selection. No automatic fallback.
DEFAULT_NETWORK_MODE = "LTE"
LTE_PPP_TIMEOUT_MS = 60000  # Per-attempt recovery, not a connection deadline.
LTE_RETRY_INITIAL_MS = 5000
LTE_RETRY_MAX_MS = 30000
WIFI_RETRY_MS = 30000
