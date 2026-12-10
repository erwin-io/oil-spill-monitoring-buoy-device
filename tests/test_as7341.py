"""Offline tests for the restored AS7341 acquisition adapter."""
import unittest
from unittest.mock import patch
from drivers.as7341 import SpectralSensor, AS7341, CHANNELS

class DriverTests(unittest.TestCase):
    def test_part_id_mask_accepts_only_as7341(self):
        for raw, expected in ((0x24, True), (0x27, True), (0x81, False), (0, False)):
            chip = AS7341.__new__(AS7341)
            chip._address = 0x39
            chip._measuremode = 0
            with patch.object(chip, "disable"), patch.object(chip, "enable"), \
                 patch.object(chip, "_read_byte", return_value=raw), \
                 patch.object(chip, "set_measure_mode"), patch("drivers.as7341.sleep_ms"):
                self.assertEqual(chip.reset(), expected)

    def test_two_smux_groups_return_eight_channels(self):
        with patch("drivers.as7341.AS7341") as driver:
            chip = driver.return_value
            chip.isconnected.return_value = True
            chip.get_overflow_count.return_value = 18000
            chip.get_spectral_data.side_effect = [(1,2,3,4,9,10), (5,6,7,8,9,10)]
            sensor = SpectralSensor(None, None)
            self.assertEqual(sensor.read_spectrum(), dict(zip(CHANNELS, range(1,9))))
            self.assertEqual([c.args[0] for c in chip.start_measure.call_args_list], ["F1F4CN", "F5F8CN"])
            chip.set_spectral_measurement.assert_called_with(False)

    def test_saturation_disables_sensor_measurement(self):
        with patch("drivers.as7341.AS7341") as driver:
            chip = driver.return_value
            chip.isconnected.return_value = True
            chip.get_overflow_count.return_value = 18000
            chip.get_spectral_data.return_value = (18000,0,0,0,0,0)
            with self.assertRaises(ValueError):
                SpectralSensor(None, None).read_spectrum()
            chip.set_spectral_measurement.assert_called_with(False)
