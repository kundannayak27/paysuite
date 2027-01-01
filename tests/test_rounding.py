import unittest

from paysuite.tests import helpers  # noqa: F401
from paysuite.core import money, rounding, timefmt


class RoundPenceTest(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(rounding.round_pence(120, 60), 2)

    def test_below_half(self):
        self.assertEqual(rounding.round_pence(1, 3), 0)

    def test_half_goes_up(self):
        self.assertEqual(rounding.round_pence(1, 2), 1)
        self.assertEqual(rounding.round_pence(3, 2), 2)

    def test_above_half(self):
        self.assertEqual(rounding.round_pence(2, 3), 1)

    def test_shift_amount(self):
        # 7h30 at 12.21 is 91.575 -> 91.58
        self.assertEqual(rounding.round_pence(450 * 1221 * 2, 120), 9158)

    def test_zero_denominator(self):
        with self.assertRaises(ValueError):
            rounding.round_pence(1, 0)


class PoundsTest(unittest.TestCase):
    def test_half_even(self):
        self.assertEqual(rounding.pounds_half_even(150), 2)
        self.assertEqual(rounding.pounds_half_even(250), 2)
        self.assertEqual(rounding.pounds_half_even(251), 3)
        self.assertEqual(rounding.pounds_half_even(49), 0)

    def test_percent(self):
        self.assertEqual(rounding.percent_of(1000, 12), 120)
        self.assertEqual(rounding.percent_of(1004, 12), 120)
        self.assertEqual(rounding.percent_of(1005, 10), 101)


class FormatTest(unittest.TestCase):
    def test_money(self):
        self.assertEqual(money.money(0), "0.00")
        self.assertEqual(money.money(5), "0.05")
        self.assertEqual(money.money(123456789), "1,234,567.89")
        self.assertEqual(money.money(-100050), "-1,000.50")

    def test_grouped(self):
        self.assertEqual(money.grouped(999), "999")
        self.assertEqual(money.grouped(1000), "1,000")

    def test_hours(self):
        self.assertEqual(timefmt.hours(0), "0:00")
        self.assertEqual(timefmt.hours(125), "2:05")
        self.assertEqual(timefmt.hours(6000), "100:00")

    def test_decimal_hours(self):
        self.assertEqual(timefmt.decimal_hours(125), "2.08")
        self.assertEqual(timefmt.decimal_hours(1), "0.02")
        self.assertEqual(timefmt.decimal_hours(90), "1.50")

    def test_tenth_hours(self):
        self.assertEqual(timefmt.tenth_hours(125), "2.1")
        self.assertEqual(timefmt.tenth_hours(3), "0.1")
        self.assertEqual(timefmt.tenth_hours(2), "0.0")


if __name__ == "__main__":
    unittest.main()
