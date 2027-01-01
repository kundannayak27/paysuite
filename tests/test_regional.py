"""Tests for regional summaries (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.regional import airports as m_airports
from paysuite.regional import london as m_london
from paysuite.regional import national as m_national
from paysuite.regional import north as m_north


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


class AirportsTest(unittest.TestCase):
    def test_reports_run(self):
        shifts = fixture_shifts()
        self.assertTrue(m_airports.render(shifts)[0].startswith("REGIONAL SUMMARY"))
        self.assertTrue(m_airports.render_sites(shifts))
        self.assertTrue(m_airports.csv_rows(shifts)[0].startswith("region,"))
        self.assertIsInstance(m_airports.alerts(shifts), list)
        self.assertTrue(m_airports.render_budget(shifts)[0].startswith("BUDGET"))

    def test_agency_usage(self):
        agency, direct, share = m_airports.agency_usage(fixture_shifts())
        self.assertGreaterEqual(share, 0)
        self.assertLessEqual(share, 100)

    def test_trend(self):
        figures = m_airports.figures(fixture_shifts())
        self.assertTrue(m_airports.render_trend(m_airports.trend(figures, {})))


class LondonTest(unittest.TestCase):
    def test_reports_run(self):
        shifts = fixture_shifts()
        self.assertTrue(m_london.render(shifts)[0].startswith("REGIONAL SUMMARY"))
        self.assertTrue(m_london.render_sites(shifts))
        self.assertTrue(m_london.csv_rows(shifts)[0].startswith("region,"))
        self.assertIsInstance(m_london.alerts(shifts), list)
        self.assertTrue(m_london.render_budget(shifts)[0].startswith("BUDGET"))

    def test_agency_usage(self):
        agency, direct, share = m_london.agency_usage(fixture_shifts())
        self.assertGreaterEqual(share, 0)
        self.assertLessEqual(share, 100)

    def test_trend(self):
        figures = m_london.figures(fixture_shifts())
        self.assertTrue(m_london.render_trend(m_london.trend(figures, {})))


class NationalTest(unittest.TestCase):
    def test_reports_run(self):
        shifts = fixture_shifts()
        self.assertTrue(m_national.render(shifts)[0].startswith("REGIONAL SUMMARY"))
        self.assertTrue(m_national.render_sites(shifts))
        self.assertTrue(m_national.csv_rows(shifts)[0].startswith("region,"))
        self.assertIsInstance(m_national.alerts(shifts), list)
        self.assertTrue(m_national.render_budget(shifts)[0].startswith("BUDGET"))

    def test_agency_usage(self):
        agency, direct, share = m_national.agency_usage(fixture_shifts())
        self.assertGreaterEqual(share, 0)
        self.assertLessEqual(share, 100)

    def test_trend(self):
        figures = m_national.figures(fixture_shifts())
        self.assertTrue(m_national.render_trend(m_national.trend(figures, {})))


class NorthTest(unittest.TestCase):
    def test_reports_run(self):
        shifts = fixture_shifts()
        self.assertTrue(m_north.render(shifts)[0].startswith("REGIONAL SUMMARY"))
        self.assertTrue(m_north.render_sites(shifts))
        self.assertTrue(m_north.csv_rows(shifts)[0].startswith("region,"))
        self.assertIsInstance(m_north.alerts(shifts), list)
        self.assertTrue(m_north.render_budget(shifts)[0].startswith("BUDGET"))

    def test_agency_usage(self):
        agency, direct, share = m_north.agency_usage(fixture_shifts())
        self.assertGreaterEqual(share, 0)
        self.assertLessEqual(share, 100)

    def test_trend(self):
        figures = m_north.figures(fixture_shifts())
        self.assertTrue(m_north.render_trend(m_north.trend(figures, {})))


if __name__ == "__main__":
    unittest.main()
