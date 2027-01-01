import unittest

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.premiums import night


def one(row):
    staff, _ = helpers.staff_for(timesheet([row]))
    return staff[0].lines[0]


class NightTest(unittest.TestCase):
    def test_band_minutes(self):
        start = 739698 * 1440 + 20 * 60
        self.assertEqual(night.band_minutes(start, start + 600), 480)

    def test_evening_shift(self):
        line = one(shift("E1044", "2026-03-24 14:00", "2026-03-24 22:30", brk=30))
        self.assertEqual(line.night, 30)

    def test_night_supplement(self):
        line = one(shift("E1044", "2026-03-24 22:00", "2026-03-25 06:00", grade="A1", brk=30))
        self.assertEqual(line.night, 450)
        # 7.5h x 12.21 x 20% = 18.315
        self.assertEqual(line.night_pay, 1832)

    def test_night_grade_percent(self):
        line = one(shift("E1044", "2026-03-24 22:00", "2026-03-25 06:00", grade="NT", brk=30))
        self.assertEqual(line.night_pay, 3822)

    def test_morning_overlap(self):
        line = one(shift("E1044", "2026-03-24 05:00", "2026-03-24 13:00", brk=30))
        self.assertEqual(line.night, 60)


class CallInTest(unittest.TestCase):
    def test_short_shift_topped_up(self):
        line = one(shift("E1044", "2026-03-24 10:00", "2026-03-24 12:00", grade="A1"))
        self.assertEqual(line.callin, 60)
        self.assertEqual(line.callin_pay, 1221)

    def test_three_hours_no_topup(self):
        line = one(shift("E1044", "2026-03-24 10:00", "2026-03-24 13:00"))
        self.assertEqual(line.callin, 0)
        self.assertEqual(line.callin_pay, 0)

    def test_three_and_a_half_hours(self):
        line = one(shift("E1044", "2026-03-24 10:00", "2026-03-24 13:30"))
        self.assertEqual(line.callin, 0)


class AllowanceTest(unittest.TestCase):
    def test_early_start(self):
        self.assertEqual(one(shift("E1044", "2026-03-24 04:00", "2026-03-24 12:00", brk=30)).allowance, 650)
        self.assertEqual(one(shift("E1044", "2026-03-24 05:29", "2026-03-24 12:00", brk=30)).allowance, 650)
        self.assertEqual(one(shift("E1044", "2026-03-24 05:30", "2026-03-24 12:00", brk=30)).allowance, 0)

    def test_meal(self):
        self.assertEqual(one(shift("E1044", "2026-03-24 06:00", "2026-03-24 18:00", brk=30)).allowance, 840)
        self.assertEqual(one(shift("E1044", "2026-03-24 06:00", "2026-03-24 17:59", brk=30)).allowance, 0)

    def test_location(self):
        line = one(shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", grade="A1", site="LHR", brk=30))
        self.assertEqual(line.basic, 10245)


class RestTest(unittest.TestCase):
    def test_short_rest_paid(self):
        rows = [shift("E1044", "2026-03-24 14:00", "2026-03-24 23:00", brk=30),
                shift("E1044", "2026-03-25 07:00", "2026-03-25 15:00", brk=30)]
        staff, _ = helpers.staff_for(timesheet(rows))
        self.assertEqual([l.rest_pay for l in staff[0].lines], [0, 1500])

    def test_eleven_hours_is_enough(self):
        rows = [shift("E1044", "2026-03-24 12:00", "2026-03-24 20:00", brk=30),
                shift("E1044", "2026-03-25 07:00", "2026-03-25 15:00", brk=30)]
        staff, _ = helpers.staff_for(timesheet(rows))
        self.assertEqual(staff[0].lines[1].rest_pay, 0)

    def test_cap(self):
        rows = []
        for d in range(23, 29):
            rows.append(shift("E1044", "2026-03-%02d 15:00" % d, "2026-03-%02d 23:00" % d, brk=30))
            rows.append(shift("E1044", "2026-03-%02d 05:00" % (d + 1), "2026-03-%02d 09:00" % (d + 1)))
        staff, _ = helpers.staff_for(timesheet(rows))
        self.assertEqual(sum(1 for l in staff[0].lines if l.rest_pay), 3)

    def test_agency_not_paid(self):
        rows = [shift("E9100", "2026-03-24 14:00", "2026-03-24 23:00", brk=30),
                shift("E9100", "2026-03-25 07:00", "2026-03-25 15:00", brk=30)]
        staff, _ = helpers.staff_for(timesheet(rows))
        self.assertEqual(staff[0].lines[1].rest_pay, 0)


if __name__ == "__main__":
    unittest.main()
