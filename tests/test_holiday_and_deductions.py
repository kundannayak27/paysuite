import unittest

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.bacs import netpay
from paysuite.calc import deductions, holiday
from paysuite.core.records import EmployeePay


class HolidayTest(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(holiday.holiday_kind("2026-12-25"), "christmas")
        self.assertEqual(holiday.holiday_kind("2025-12-25"), "christmas")
        self.assertEqual(holiday.holiday_kind("2026-04-06"), "holiday")
        self.assertIsNone(holiday.holiday_kind("2026-12-26"))
        self.assertIsNone(holiday.holiday_kind("2025-12-26"))

    def test_double_time(self):
        staff, _ = helpers.staff_for(timesheet([shift("E1044", "2026-04-06 08:00", "2026-04-06 16:00", brk=30)]))
        line = staff[0].lines[0]
        self.assertTrue(line.holiday)
        self.assertEqual(line.basic, 18315)

    def test_holiday_overtime_at_double_time(self):
        staff, _ = helpers.staff_for(timesheet([shift("E1044", "2026-04-06 06:00", "2026-04-06 17:30", brk=30)]))
        line = staff[0].lines[0]
        self.assertEqual(line.overtime, 60)
        self.assertEqual(line.extra, 2442)

    def test_christmas_triple_time(self):
        staff, _ = helpers.staff_for(timesheet([shift("E1044", "2026-12-25 08:00", "2026-12-25 12:00")]))
        self.assertEqual(staff[0].lines[0].basic, 14652)


class DeductionsTest(unittest.TestCase):
    def setUp(self):
        helpers.setup_settings()

    def test_below_thresholds(self):
        emp = EmployeePay("E1044", False)
        emp.gross = 20000
        deductions.apply(emp)
        self.assertEqual((emp.pension, emp.tax, emp.ni), (0, 0, 0))

    def test_pension(self):
        self.assertEqual(deductions.pension(24010), 1)
        self.assertEqual(deductions.pension(124000), 5000)

    def test_tax_on_whole_pounds(self):
        # taxable 101.99 -> tax on 101 pounds
        self.assertEqual(deductions.income_tax(48500 + 10199, 0), 2020)

    def test_ni_truncated(self):
        self.assertEqual(deductions.national_insurance(48000 + 1299), 103)

    def test_bacs_agrees_with_payslip(self):
        for gross in (0, 24000, 30001, 48499, 48500, 60123, 98765, 150000, 333333):
            emp = EmployeePay("E1044", False)
            emp.gross = gross
            deductions.apply(emp)
            self.assertEqual(netpay.net_pay(emp), emp.net, gross)


if __name__ == "__main__":
    unittest.main()
