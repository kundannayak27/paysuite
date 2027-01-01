"""Tests for holiday entitlement (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.leave import fulltime as m_fulltime
from paysuite.leave import variable as m_variable
from paysuite.leave import zero as m_zero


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


class FulltimeTest(unittest.TestCase):
    def test_example(self):
        self.assertTrue(m_fulltime.example()[0].startswith("HOLIDAY STATEMENT"))

    def test_booking_on_holiday(self):
        balance = m_fulltime.LeaveBalance("E1001", 100000)
        problems = m_fulltime.check_booking(balance, date(2026, 4, 6), date(2026, 4, 6), 450)
        self.assertEqual(problems, ["2026-04-06 is a public holiday"])

    def test_carry_over(self):
        balance = m_fulltime.LeaveBalance("E1001", 1000, 0)
        self.assertEqual(m_fulltime.carry_over(balance), min(1000, m_fulltime.CARRY_OVER_MINUTES))


class VariableTest(unittest.TestCase):
    def test_example(self):
        self.assertTrue(m_variable.example()[0].startswith("HOLIDAY STATEMENT"))

    def test_booking_on_holiday(self):
        balance = m_variable.LeaveBalance("E1001", 100000)
        problems = m_variable.check_booking(balance, date(2026, 4, 6), date(2026, 4, 6), 450)
        self.assertEqual(problems, ["2026-04-06 is a public holiday"])

    def test_carry_over(self):
        balance = m_variable.LeaveBalance("E1001", 1000, 0)
        self.assertEqual(m_variable.carry_over(balance), min(1000, m_variable.CARRY_OVER_MINUTES))


class ZeroTest(unittest.TestCase):
    def test_example(self):
        self.assertTrue(m_zero.example()[0].startswith("HOLIDAY STATEMENT"))

    def test_booking_on_holiday(self):
        balance = m_zero.LeaveBalance("E1001", 100000)
        problems = m_zero.check_booking(balance, date(2026, 4, 6), date(2026, 4, 6), 450)
        self.assertEqual(problems, ["2026-04-06 is a public holiday"])

    def test_carry_over(self):
        balance = m_zero.LeaveBalance("E1001", 1000, 0)
        self.assertEqual(m_zero.carry_over(balance), min(1000, m_zero.CARRY_OVER_MINUTES))


if __name__ == "__main__":
    unittest.main()
