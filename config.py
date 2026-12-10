"""Verified-at-installation pin candidates and fixed POC timing."""
PUMP_PIN = 14
I2C_SDA = 8
I2C_SCL = 9
A7670C_CONFIG = {"uart_id": 1, "tx_pin": 17, "rx_pin": 18, "baudrate": 115200}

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
