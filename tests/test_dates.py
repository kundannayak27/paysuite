import unittest
from datetime import date

from paysuite.tests import helpers  # noqa: F401
from paysuite.core import dates, periods


def ordinal(text):
    return date(*[int(p) for p in text.split("-")]).toordinal()


class ParseStampTest(unittest.TestCase):
    def test_valid(self):
        stamp = dates.parse_stamp("2026-03-24 07:55")
        self.assertEqual(stamp % 1440, 7 * 60 + 55)
        self.assertEqual(dates.day_text(stamp // 1440), "2026-03-24")

    def test_invalid(self):
        for text in ["2026-03-24 7:55", "2026-03-24T07:55", "2026-02-30 08:00", "2026-03-24 24:00",
                     "24/03/2026 07:55", "2026-03-24 07:55:00", "2026-13-02 09:00", "", "1999-12-31 23:00",
                     "2026-03-24 07:60"]:
            self.assertIsNone(dates.parse_stamp(text), text)


class WeekTest(unittest.TestCase):
    def test_week_commencing_monday(self):
        self.assertEqual(dates.day_text(dates.week_commencing(ordinal("2026-03-25"))), "2026-03-23")
        self.assertEqual(dates.day_text(dates.week_commencing(ordinal("2026-03-23"))), "2026-03-23")
        self.assertEqual(dates.day_text(dates.week_commencing(ordinal("2026-03-29"))), "2026-03-23")

    def test_same_week(self):
        self.assertTrue(dates.same_week(ordinal("2026-03-23"), ordinal("2026-03-29")))
        self.assertFalse(dates.same_week(ordinal("2026-03-29"), ordinal("2026-03-30")))


class PeriodTest(unittest.TestCase):
    def test_period_from_midweek(self):
        first, last = periods.period_for(ordinal("2026-03-26"))
        self.assertEqual(dates.day_text(first), "2026-03-23")
        self.assertEqual(dates.day_text(last), "2026-04-05")

    def test_label(self):
        self.assertEqual(periods.period_label(None), "NONE")


class ClockChangeTest(unittest.TestCase):
    def test_last_sundays_2026(self):
        self.assertEqual(dates.day_text(dates.last_sunday(2026, 3)), "2026-03-29")
        self.assertEqual(dates.day_text(dates.last_sunday(2026, 10)), "2026-10-25")
        self.assertEqual(dates.day_text(dates.last_sunday(2026, 12)), "2026-12-27")

    def test_spring_night_shift(self):
        start = dates.parse_stamp("2026-03-28 22:00")
        end = dates.parse_stamp("2026-03-29 06:00")
        self.assertEqual(dates.clock_change_adjustment(start, end), -60)

    def test_autumn_night_shift(self):
        start = dates.parse_stamp("2026-10-24 22:00")
        end = dates.parse_stamp("2026-10-25 06:00")
        self.assertEqual(dates.clock_change_adjustment(start, end), 60)

    def test_ending_on_the_change(self):
        start = dates.parse_stamp("2026-03-28 22:00")
        end = dates.parse_stamp("2026-03-29 02:00")
        self.assertEqual(dates.clock_change_adjustment(start, end), -60)

    def test_ordinary_day(self):
        start = dates.parse_stamp("2026-03-27 22:00")
        end = dates.parse_stamp("2026-03-28 06:00")
        self.assertEqual(dates.clock_change_adjustment(start, end), 0)


if __name__ == "__main__":
    unittest.main()
