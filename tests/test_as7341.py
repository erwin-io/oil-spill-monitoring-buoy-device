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
            chip.set_again.assert_called_once_with(9)
            chip.set_atime.assert_called_once_with(119)
            chip.set_astep.assert_called_once_with(599)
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

    def test_waits_for_smux_and_full_integration_before_adc_read(self):
        from unittest.mock import Mock
        from drivers.as7341_smux_select import AS7341_SMUX_SELECT
        chip = AS7341.__new__(AS7341)
        chip._measuremode = 0
        chip._address = 0x39
        chip._bus = Mock()
        events = []
        with patch.object(chip, "_set_bank"), patch.object(chip, "_modify_reg"), \
             patch.object(chip, "_write_byte"), \
             patch.object(chip, "set_spectral_measurement", side_effect=lambda v: events.append(("adc", v))), \
             patch.object(chip, "set_smux", side_effect=lambda v: events.append(("smux", v))), \
             patch.object(chip, "_read_byte", side_effect=[0x11, 0x01]), \
             patch.object(chip, "get_integration_time", return_value=50.04), \
             patch.object(chip, "measurement_completed", side_effect=lambda: events.append(("ready", True)) or True), \
             patch("drivers.as7341.sleep_ms", side_effect=lambda v: events.append(("sleep", v))):
            chip.start_measure("F1F4CN")
        self.assertEqual(events, [("adc", False), ("smux", True), ("sleep", 2),
                                  ("adc", True), ("sleep", 52), ("ready", True)])
        self.assertEqual([c.args for c in chip._bus.writeto_mem.call_args_list],
                         [(0x39, i, bytes([v])) for i, v in enumerate(AS7341_SMUX_SELECT["F1F4CN"])])

    def test_smux_timeout_never_starts_adc(self):
        chip = AS7341.__new__(AS7341)
        chip._measuremode = 0
        with patch.object(chip, "_set_bank"), patch.object(chip, "_modify_reg"), \
             patch.object(chip, "_write_byte"), patch.object(chip, "set_smux") as smux, \
             patch.object(chip, "_read_byte", return_value=0x11), \
             patch.object(chip, "set_spectral_measurement") as adc, patch("drivers.as7341.sleep_ms"):
            with self.assertRaisesRegex(OSError, "SMUX timeout"):
                chip.start_measure()
            self.assertTrue(all(c.args == (False,) for c in adc.call_args_list))
            smux.assert_called_with(False)

    def test_adc_timeout_disables_measurement(self):
        chip = AS7341.__new__(AS7341)
        chip._measuremode = 0
        with patch.object(chip, "_set_bank"), patch.object(chip, "_modify_reg"), \
             patch.object(chip, "_write_byte"), patch.object(chip, "set_smux"), \
             patch.object(chip, "_read_byte", return_value=1), \
             patch.object(chip, "get_integration_time", return_value=50.04), \
             patch.object(chip, "measurement_completed", return_value=False), \
             patch.object(chip, "set_spectral_measurement") as adc, patch("drivers.as7341.sleep_ms"):
            with self.assertRaisesRegex(OSError, "measurement timeout"):
                chip.start_measure()
            adc.assert_called_with(False)
