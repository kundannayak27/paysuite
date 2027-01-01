"""Tests for rota planners (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.rota import airport_cover as m_airport_cover
from paysuite.rota import cleaning as m_cleaning
from paysuite.rota import london_cont as m_london_cont
from paysuite.rota import maintenance as m_maintenance
from paysuite.rota import north_days as m_north_days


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


class AirportCoverTest(unittest.TestCase):
    def setUp(self):
        self.rota = m_airport_cover.plan(date(2026, 3, 23), ["E1001", "E1002", "E1003", "E1004", "E1005"])

    def test_example(self):
        self.assertTrue(m_airport_cover.example()[0].startswith("ROTA"))

    def test_plan_has_slots(self):
        self.assertGreater(len(self.rota.slots), 20)
        self.assertIsInstance(m_airport_cover.check(self.rota), list)

    def test_fairness_and_fatigue(self):
        self.assertTrue(m_airport_cover.fairness_report(self.rota))
        self.assertEqual(sorted(m_airport_cover.fatigue(self.rota)), self.rota.people)

    def test_swap_unknown_shift(self):
        problems = m_airport_cover.apply_swap(self.rota, m_airport_cover.SwapRequest("E9999", "E1001", date(2026, 3, 23)))
        self.assertTrue(problems)

    def test_publish(self):
        self.assertEqual(len(m_airport_cover.publish_lines(self.rota)), len(self.rota.slots))

    def test_annual_account(self):
        account = m_airport_cover.AnnualAccount("E1001")
        account.add_rota(self.rota)
        self.assertGreater(account.rostered, 0)
        self.assertEqual(len(m_airport_cover.annual_statement(account)), 5)


class CleaningTest(unittest.TestCase):
    def setUp(self):
        self.rota = m_cleaning.plan(date(2026, 3, 23), ["E1001", "E1002", "E1003", "E1004", "E1005"])

    def test_example(self):
        self.assertTrue(m_cleaning.example()[0].startswith("ROTA"))

    def test_plan_has_slots(self):
        self.assertGreater(len(self.rota.slots), 20)
        self.assertIsInstance(m_cleaning.check(self.rota), list)

    def test_fairness_and_fatigue(self):
        self.assertTrue(m_cleaning.fairness_report(self.rota))
        self.assertEqual(sorted(m_cleaning.fatigue(self.rota)), self.rota.people)

    def test_swap_unknown_shift(self):
        problems = m_cleaning.apply_swap(self.rota, m_cleaning.SwapRequest("E9999", "E1001", date(2026, 3, 23)))
        self.assertTrue(problems)

    def test_publish(self):
        self.assertEqual(len(m_cleaning.publish_lines(self.rota)), len(self.rota.slots))

    def test_annual_account(self):
        account = m_cleaning.AnnualAccount("E1001")
        account.add_rota(self.rota)
        self.assertGreater(account.rostered, 0)
        self.assertEqual(len(m_cleaning.annual_statement(account)), 5)


class LondonContTest(unittest.TestCase):
    def setUp(self):
        self.rota = m_london_cont.plan(date(2026, 3, 23), ["E1001", "E1002", "E1003", "E1004", "E1005"])

    def test_example(self):
        self.assertTrue(m_london_cont.example()[0].startswith("ROTA"))

    def test_plan_has_slots(self):
        self.assertGreater(len(self.rota.slots), 20)
        self.assertIsInstance(m_london_cont.check(self.rota), list)

    def test_fairness_and_fatigue(self):
        self.assertTrue(m_london_cont.fairness_report(self.rota))
        self.assertEqual(sorted(m_london_cont.fatigue(self.rota)), self.rota.people)

    def test_swap_unknown_shift(self):
        problems = m_london_cont.apply_swap(self.rota, m_london_cont.SwapRequest("E9999", "E1001", date(2026, 3, 23)))
        self.assertTrue(problems)

    def test_publish(self):
        self.assertEqual(len(m_london_cont.publish_lines(self.rota)), len(self.rota.slots))

    def test_annual_account(self):
        account = m_london_cont.AnnualAccount("E1001")
        account.add_rota(self.rota)
        self.assertGreater(account.rostered, 0)
        self.assertEqual(len(m_london_cont.annual_statement(account)), 5)


class MaintenanceTest(unittest.TestCase):
    def setUp(self):
        self.rota = m_maintenance.plan(date(2026, 3, 23), ["E1001", "E1002", "E1003", "E1004", "E1005"])

    def test_example(self):
        self.assertTrue(m_maintenance.example()[0].startswith("ROTA"))

    def test_plan_has_slots(self):
        self.assertGreater(len(self.rota.slots), 20)
        self.assertIsInstance(m_maintenance.check(self.rota), list)

    def test_fairness_and_fatigue(self):
        self.assertTrue(m_maintenance.fairness_report(self.rota))
        self.assertEqual(sorted(m_maintenance.fatigue(self.rota)), self.rota.people)

    def test_swap_unknown_shift(self):
        problems = m_maintenance.apply_swap(self.rota, m_maintenance.SwapRequest("E9999", "E1001", date(2026, 3, 23)))
        self.assertTrue(problems)

    def test_publish(self):
        self.assertEqual(len(m_maintenance.publish_lines(self.rota)), len(self.rota.slots))

    def test_annual_account(self):
        account = m_maintenance.AnnualAccount("E1001")
        account.add_rota(self.rota)
        self.assertGreater(account.rostered, 0)
        self.assertEqual(len(m_maintenance.annual_statement(account)), 5)


class NorthDaysTest(unittest.TestCase):
    def setUp(self):
        self.rota = m_north_days.plan(date(2026, 3, 23), ["E1001", "E1002", "E1003", "E1004", "E1005"])

    def test_example(self):
        self.assertTrue(m_north_days.example()[0].startswith("ROTA"))

    def test_plan_has_slots(self):
        self.assertGreater(len(self.rota.slots), 20)
        self.assertIsInstance(m_north_days.check(self.rota), list)

    def test_fairness_and_fatigue(self):
        self.assertTrue(m_north_days.fairness_report(self.rota))
        self.assertEqual(sorted(m_north_days.fatigue(self.rota)), self.rota.people)

    def test_swap_unknown_shift(self):
        problems = m_north_days.apply_swap(self.rota, m_north_days.SwapRequest("E9999", "E1001", date(2026, 3, 23)))
        self.assertTrue(problems)

    def test_publish(self):
        self.assertEqual(len(m_north_days.publish_lines(self.rota)), len(self.rota.slots))

    def test_annual_account(self):
        account = m_north_days.AnnualAccount("E1001")
        account.add_rota(self.rota)
        self.assertGreater(account.rostered, 0)
        self.assertEqual(len(m_north_days.annual_statement(account)), 5)


if __name__ == "__main__":
    unittest.main()
