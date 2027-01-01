import unittest

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.reports import costing

TWO_CENTRES = timesheet([
    shift("E2210", "2026-03-24 08:00", "2026-03-24 16:30", grade="B1", cc="2126", brk=30),
    shift("E2210", "2026-03-25 08:00", "2026-03-25 16:30", grade="B1", cc="7015", brk=30),
    shift("E3301", "2026-03-24 08:00", "2026-03-24 16:30", grade="A2", cc="7015", brk=30),
    shift("E9120", "2026-03-24 06:00", "2026-03-24 14:00", grade="A1", cc="2126", brk=30),
])


class CostingTest(unittest.TestCase):
    def test_layout(self):
        out, status = helpers.run_text("costing", TWO_CENTRES)
        lines = out.splitlines()
        self.assertEqual(status, 0)
        self.assertEqual(lines[0], "PAYSUITE 6.0 LABOUR COSTING")
        self.assertEqual(lines[1], "CC        HOURS    DIRECT    AGENCY    ONCOST     TOTAL")
        self.assertTrue(lines[-1].startswith("TOTAL"))

    def test_rows_by_total(self):
        staff, _ = helpers.staff_for(TWO_CENTRES, batch=True)
        rows = costing.cost_rows(staff)
        totals = [row[5] for row in rows]
        self.assertEqual(totals, sorted(totals, reverse=True))

    def test_centres_listed(self):
        staff, _ = helpers.staff_for(TWO_CENTRES, batch=True)
        centres = list({line.shift.cc for emp in staff for line in emp.lines})
        rows = costing.cost_rows(staff)
        self.assertEqual(centres, [row[0] for row in rows])

    def test_rejected_counts(self):
        text = TWO_CENTRES + "S9,E1,A1,2026-03-24 08:00,2026-03-24 16:00,MAN1,2126,30\n"
        out, status = helpers.run_text("costing", text)
        self.assertEqual(status, 1)
        self.assertEqual(out.splitlines()[-2:], ["REJECTED", "  BAD EMPLOYEE         1"])

    def test_tenths_of_an_hour(self):
        out, _ = helpers.run_text("costing", TWO_CENTRES)
        self.assertIn("     31.5", out.splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
