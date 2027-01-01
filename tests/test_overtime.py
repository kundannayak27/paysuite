import unittest

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.calc.overtime import OvertimeTracker


class TrackerTest(unittest.TestCase):
    def setUp(self):
        helpers.setup_settings()

    def test_daily_threshold(self):
        tracker = OvertimeTracker()
        self.assertEqual(tracker.add_shift(100, 540), 0)
        self.assertEqual(tracker.add_shift(101, 660), 60)

    def test_two_shifts_same_day(self):
        tracker = OvertimeTracker()
        self.assertEqual(tracker.add_shift(100, 300), 0)
        self.assertEqual(tracker.add_shift(100, 360), 60)

    def test_weekly_threshold_on_regular_minutes(self):
        # Monday 2026-03-23 is ordinal 739698
        monday = 739698
        tracker = OvertimeTracker()
        results = [tracker.add_shift(monday + d, 570) for d in range(5)]
        # 5 x 570 = 2850; daily OT none; weekly over 2400 -> 450 on the last shifts
        self.assertEqual(results, [0, 0, 0, 0, 450])

    def test_daily_minutes_do_not_count_towards_week(self):
        monday = 739698
        tracker = OvertimeTracker()
        results = [tracker.add_shift(monday + d, 660) for d in range(4)]
        self.assertEqual(results, [60, 60, 60, 60])
        # 4 x 600 regular = 2400 so far: the next shift is all weekly overtime
        self.assertEqual(tracker.add_shift(monday + 4, 300), 300)

    def test_new_week_resets(self):
        monday = 739698
        tracker = OvertimeTracker()
        for d in range(5):
            tracker.add_shift(monday + d, 570)
        self.assertEqual(tracker.add_shift(monday + 7, 570), 0)

    def test_sunday_belongs_to_week_before(self):
        monday = 739698
        tracker = OvertimeTracker()
        for d in range(4):
            tracker.add_shift(monday + d, 600)
        self.assertEqual(tracker.add_shift(monday + 6, 300), 300)


class EngineOvertimeTest(unittest.TestCase):
    def test_seventh_day_all_overtime(self):
        rows = [shift("E1044", "2026-03-%02d 08:00" % d, "2026-03-%02d 12:00" % d) for d in range(23, 30)]
        staff, _ = helpers.staff_for(timesheet(rows))
        lines = staff[0].lines
        self.assertFalse(lines[5].seventh)
        self.assertTrue(lines[6].seventh)
        self.assertEqual(lines[6].overtime, lines[6].paid)

    def test_supervisor_exempt(self):
        rows = [shift("E1044", "2026-03-24 06:00", "2026-03-24 19:00", grade="S1", brk=30)]
        staff, _ = helpers.staff_for(timesheet(rows))
        self.assertEqual(staff[0].lines[0].overtime, 0)
        self.assertEqual(staff[0].lines[0].regular, 750)

    def test_overtime_pay_rate(self):
        rows = [shift("E1044", "2026-03-24 06:00", "2026-03-24 17:30", grade="B1", brk=30)]
        staff, _ = helpers.staff_for(timesheet(rows))
        line = staff[0].lines[0]
        self.assertEqual(line.overtime, 60)
        self.assertEqual(line.extra, 2078)   # 1h x 13.85 x 1.5 = 20.775
        self.assertEqual(line.basic, 13850)

    def test_agency_overtime_plain_time(self):
        rows = [shift("E9201", "2026-03-24 06:00", "2026-03-24 17:30", grade="B1", brk=30)]
        staff, _ = helpers.staff_for(timesheet(rows))
        self.assertTrue(staff[0].agency)
        self.assertEqual(staff[0].lines[0].extra, 1385)

    def test_direct_block_is_direct(self):
        rows = [shift("E9730", "2026-03-24 06:00", "2026-03-24 17:30", grade="B1", brk=30)]
        staff, _ = helpers.staff_for(timesheet(rows))
        self.assertFalse(staff[0].agency)


if __name__ == "__main__":
    unittest.main()
