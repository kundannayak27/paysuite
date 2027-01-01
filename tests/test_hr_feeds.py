"""Tests for HR feeds (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.integrations.hr import ciphr as m_ciphr
from paysuite.integrations.hr import peoplehr as m_peoplehr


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


class CiphrTest(unittest.TestCase):
    def test_parse_and_warn(self):
        d = m_ciphr.DELIMITER
        people = m_ciphr.parse([d.join([m_ciphr.KEY_FIELD, "grade", "start", "leave"]),
                             d.join(["2210", "A1", "2020-01-01", "2026-03-24"])])
        warnings = m_ciphr.warnings_for(fixture_staff(), people)
        self.assertTrue(any("contract grade A1" in w for w in warnings))
        self.assertTrue(any("after leaving" in w for w in warnings))


class PeoplehrTest(unittest.TestCase):
    def test_parse_and_warn(self):
        d = m_peoplehr.DELIMITER
        people = m_peoplehr.parse([d.join([m_peoplehr.KEY_FIELD, "grade", "start", "leave"]),
                             d.join(["2210", "A1", "2020-01-01", "2026-03-24"])])
        warnings = m_peoplehr.warnings_for(fixture_staff(), people)
        self.assertTrue(any("contract grade A1" in w for w in warnings))
        self.assertTrue(any("after leaving" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
