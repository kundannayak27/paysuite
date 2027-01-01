"""Tests for year-end summaries (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.yearend import ty2025 as m_ty2025
from paysuite.yearend import ty2026 as m_ty2026


FIXTURE = timesheet([
    shift("E2210", "2026-03-23 06:00", "2026-03-23 17:30", grade="B1", site="MAN1", cc="2126", brk=30),
    shift("E2210", "2026-03-24 06:00", "2026-03-24 16:30", grade="B1", site="LHR", cc="7465", brk=30),
    shift("E2210", "2026-03-25 22:00", "2026-03-26 06:00", grade="B1", site="MAN1", cc="7015", brk=30),
    shift("E10442", "2026-03-23 08:00", "2026-03-23 16:00", grade="A1", site="BHM2", cc="2126", brk=30),
    shift("E10442", "2026-03-24 08:00", "2026-03-24 10:30", grade="A1", site="BHM2", cc="2126"),
    shift("E9120", "2026-03-23 06:00", "2026-03-23 18:00", grade="A2", site="LON1", cc="8460", brk=45),
])


def fixture_staff():
    staff, _ = helpers.staff_for(FIXTURE)
    return staff


def fixture_shifts():
    from paysuite.intake import reader, validate
    by_employee, _ = validate.validate(reader.split_lines(FIXTURE.encode("latin-1")))
    return by_employee


class Ty2025Test(unittest.TestCase):
    def test_certificate(self):
        totals = m_ty2025.accumulate({}, [fixture_staff(), fixture_staff()])
        cert = m_ty2025.certificate(totals["E2210"])
        self.assertEqual(cert[2], "  PAY RUNS   2")
        self.assertTrue(m_ty2025.summary(totals))


class Ty2026Test(unittest.TestCase):
    def test_certificate(self):
        totals = m_ty2026.accumulate({}, [fixture_staff(), fixture_staff()])
        cert = m_ty2026.certificate(totals["E2210"])
        self.assertEqual(cert[2], "  PAY RUNS   2")
        self.assertTrue(m_ty2026.summary(totals))


if __name__ == "__main__":
    unittest.main()
