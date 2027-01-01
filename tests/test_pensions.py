"""Tests for pension provider files (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.integrations.pensions import aviva as m_aviva
from paysuite.integrations.pensions import nest as m_nest
from paysuite.integrations.pensions import scotwid as m_scotwid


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


class AvivaTest(unittest.TestCase):
    def setUp(self):
        self.staff = fixture_staff()

    def test_matches_payslips(self):
        records = m_aviva.member_records(self.staff)
        self.assertEqual(m_aviva.check_against_payslips(self.staff, records), [])

    def test_file_valid(self):
        lines = m_aviva.render(m_aviva.member_records(self.staff), date(2026, 4, 5).toordinal())
        self.assertEqual(m_aviva.validate_file(lines), [])

    def test_assessment(self):
        self.assertEqual(m_aviva.assess(30, 50000), m_aviva.ELIGIBLE)
        self.assertEqual(m_aviva.assess(19, 50000), m_aviva.NON_ELIGIBLE)
        self.assertEqual(m_aviva.assess(30, 1000), m_aviva.ENTITLED)
        self.assertIsNone(m_aviva.assess(80, 50000))

    def test_enrolment_actions(self):
        actions = m_aviva.enrolment_actions(self.staff, {"E2210": 30}, {}, 0)
        self.assertIn(("E10442", "missing date of birth"), actions)

    def test_history(self):
        history = m_aviva.History()
        history.add(1, m_aviva.member_records(self.staff))
        self.assertEqual(history.periods(), [1])


class NestTest(unittest.TestCase):
    def setUp(self):
        self.staff = fixture_staff()

    def test_matches_payslips(self):
        records = m_nest.member_records(self.staff)
        self.assertEqual(m_nest.check_against_payslips(self.staff, records), [])

    def test_file_valid(self):
        lines = m_nest.render(m_nest.member_records(self.staff), date(2026, 4, 5).toordinal())
        self.assertEqual(m_nest.validate_file(lines), [])

    def test_assessment(self):
        self.assertEqual(m_nest.assess(30, 50000), m_nest.ELIGIBLE)
        self.assertEqual(m_nest.assess(19, 50000), m_nest.NON_ELIGIBLE)
        self.assertEqual(m_nest.assess(30, 1000), m_nest.ENTITLED)
        self.assertIsNone(m_nest.assess(80, 50000))

    def test_enrolment_actions(self):
        actions = m_nest.enrolment_actions(self.staff, {"E2210": 30}, {}, 0)
        self.assertIn(("E10442", "missing date of birth"), actions)

    def test_history(self):
        history = m_nest.History()
        history.add(1, m_nest.member_records(self.staff))
        self.assertEqual(history.periods(), [1])


class ScotwidTest(unittest.TestCase):
    def setUp(self):
        self.staff = fixture_staff()

    def test_matches_payslips(self):
        records = m_scotwid.member_records(self.staff)
        self.assertEqual(m_scotwid.check_against_payslips(self.staff, records), [])

    def test_file_valid(self):
        lines = m_scotwid.render(m_scotwid.member_records(self.staff), date(2026, 4, 5).toordinal())
        self.assertEqual(m_scotwid.validate_file(lines), [])

    def test_assessment(self):
        self.assertEqual(m_scotwid.assess(30, 50000), m_scotwid.ELIGIBLE)
        self.assertEqual(m_scotwid.assess(19, 50000), m_scotwid.NON_ELIGIBLE)
        self.assertEqual(m_scotwid.assess(30, 1000), m_scotwid.ENTITLED)
        self.assertIsNone(m_scotwid.assess(80, 50000))

    def test_enrolment_actions(self):
        actions = m_scotwid.enrolment_actions(self.staff, {"E2210": 30}, {}, 0)
        self.assertIn(("E10442", "missing date of birth"), actions)

    def test_history(self):
        history = m_scotwid.History()
        history.add(1, m_scotwid.member_records(self.staff))
        self.assertEqual(history.periods(), [1])


if __name__ == "__main__":
    unittest.main()
