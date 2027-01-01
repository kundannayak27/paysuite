import unittest

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet

SMALL = timesheet([
    shift("E2210", "2026-03-24 08:00", "2026-03-24 16:30", grade="B1", site="MAN1", cc="2126", brk=30, sid="S100"),
    shift("E2210", "2026-03-25 08:00", "2026-03-25 16:30", grade="B1", site="MAN1", cc="2126", brk=30, sid="S101"),
    shift("E10442", "2026-03-24 22:00", "2026-03-25 06:00", grade="NT", site="LDS1", cc="7015", brk=30,
          sid="S102"),
    shift("E9120", "2026-03-24 06:00", "2026-03-24 18:00", grade="A1", site="LHR", cc="7465", brk=45, sid="S103"),
    "S104,E2210,ZZ,2026-03-26 08:00,2026-03-26 16:00,MAN1,2126,30",
])


class RegisterTest(unittest.TestCase):
    def test_layout(self):
        out, status = helpers.run_text("register", SMALL)
        lines = out.splitlines()
        self.assertEqual(status, 1)
        self.assertEqual(lines[0], "PAYSUITE 6.0 PAYROLL REGISTER")
        self.assertEqual(lines[1], "EMPLOYEE E10442")
        self.assertIn("EMPLOYEE E2210", lines)
        self.assertIn("EMPLOYEE E9120 AGENCY", lines)
        self.assertEqual(lines[2], "  S102      2026-03-24 22:00  2026-03-25 06:00  NT  LDS1   7015     "
                                   "7:30   0:00   7:30     147.42")
        self.assertIn("REJECTED", lines)
        self.assertIn("  line 6: UNKNOWN GRADE", lines)
        self.assertEqual(lines[-3], "EMPLOYEES                      3")
        self.assertEqual(lines[-2], "AGENCY STAFF                   1")

    def test_staff_ordered_as_text(self):
        out, _ = helpers.run_text("register", SMALL)
        order = [line.split()[1] for line in out.splitlines() if line.startswith("EMPLOYEE ")]
        self.assertEqual(order, ["E10442", "E2210", "E9120"])


class PayslipTest(unittest.TestCase):
    def test_layout(self):
        out, status = helpers.run_text("payslip", SMALL)
        lines = out.splitlines()
        self.assertEqual(lines[0], "PAYSUITE 6.0 PAYSLIPS")
        self.assertEqual(lines[1], "PERIOD 2026-03-23 TO 2026-04-05")
        self.assertIn("PAYSLIP E2210    GRADE B1  SITE MAN1", lines)
        self.assertIn("AGENCY WORKERS", lines)
        self.assertIn("  E9120        11.25", lines)
        self.assertIn("REJECTED LINES 1", lines)

    def test_highest_net_first(self):
        out, _ = helpers.run_text("payslip", SMALL)
        order = [line.split()[1] for line in out.splitlines() if line.startswith("PAYSLIP ")]
        self.assertEqual(order, ["E2210", "E10442"])


class ExportTest(unittest.TestCase):
    def test_layout(self):
        out, status = helpers.run_text("export", SMALL)
        lines = out.splitlines()
        self.assertEqual(lines[0], "H PAYSUITE 6.0 BACS 20260405")
        self.assertEqual([l[:9] for l in lines[1:3]], ["P E2210  ", "P E10442 "])
        self.assertTrue(lines[-1].startswith("T 000002 "))
        self.assertTrue(lines[-1].endswith(" 012652 0001"))

    def test_no_shifts(self):
        out, status = helpers.run_text("export", timesheet([]))
        self.assertEqual(out, "H PAYSUITE 6.0 BACS 00000000\nT 000000 0000000000000 000000 0000\n")
        self.assertEqual(status, 0)


class ExceptionsTest(unittest.TestCase):
    def test_flags(self):
        rows = [shift("E9120", "2026-03-%02d 06:00" % d, "2026-03-%02d 18:00" % d, brk=0) for d in range(23, 30)]
        out, status = helpers.run_text("exceptions", timesheet(rows))
        lines = out.splitlines()
        self.assertEqual(status, 1)
        self.assertEqual(lines[1], "EMPLOYEES 1  AGENCY 1")
        self.assertIn("E9120     2026-03-23  WEEK HOURS  80:30", lines)
        self.assertIn("E9120     2026-03-23  AGENCY OT   40:30", lines)
        self.assertIn("E9120     2026-03-29  SEVENTH DAY ", [l[:34] for l in lines])
        self.assertEqual(lines[-1], "TOTAL EXCEPTIONS 10")

    def test_nothing_to_report(self):
        out, status = helpers.run_text("exceptions", timesheet([
            shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", brk=30)]))
        self.assertEqual(out.splitlines()[-1], "TOTAL EXCEPTIONS 0")
        self.assertEqual(status, 0)


if __name__ == "__main__":
    unittest.main()
