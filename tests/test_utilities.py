import unittest

from pylgbst.utilities import abs_scaled_100


class UtilitiesTest(unittest.TestCase):
    def test_abs_scaled_100_whole_percents(self):
        # 0.07 * 100 is 7.000000000000001 and -0.29 * 100 is -28.999999999999996
        for percent in range(101):
            self.assertEqual(percent, abs_scaled_100(percent / 100))
            self.assertEqual(-percent, abs_scaled_100(-percent / 100))

    def test_abs_scaled_100_limits(self):
        self.assertEqual(100, abs_scaled_100(1.5))
        self.assertEqual(-100, abs_scaled_100(-1.5))
