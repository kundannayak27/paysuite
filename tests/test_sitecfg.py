"""Tests for site configuration (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.sitecfg import bhm2 as m_bhm2
from paysuite.sitecfg import brs3 as m_brs3
from paysuite.sitecfg import edi1 as m_edi1
from paysuite.sitecfg import gla1 as m_gla1
from paysuite.sitecfg import lds1 as m_lds1
from paysuite.sitecfg import lhr as m_lhr
from paysuite.sitecfg import lon1 as m_lon1
from paysuite.sitecfg import lon2 as m_lon2
from paysuite.sitecfg import man1 as m_man1
from paysuite.sitecfg import man2 as m_man2
from paysuite.sitecfg import ncl1 as m_ncl1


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


class Bhm2Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_bhm2.summary())
        self.assertGreaterEqual(m_bhm2.planned_minutes(0), 0)
        self.assertIn(m_bhm2.canteen_open(12 * 60), (True, False))


class Brs3Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_brs3.summary())
        self.assertGreaterEqual(m_brs3.planned_minutes(0), 0)
        self.assertIn(m_brs3.canteen_open(12 * 60), (True, False))


class Edi1Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_edi1.summary())
        self.assertGreaterEqual(m_edi1.planned_minutes(0), 0)
        self.assertIn(m_edi1.canteen_open(12 * 60), (True, False))


class Gla1Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_gla1.summary())
        self.assertGreaterEqual(m_gla1.planned_minutes(0), 0)
        self.assertIn(m_gla1.canteen_open(12 * 60), (True, False))


class Lds1Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_lds1.summary())
        self.assertGreaterEqual(m_lds1.planned_minutes(0), 0)
        self.assertIn(m_lds1.canteen_open(12 * 60), (True, False))


class LhrTest(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_lhr.summary())
        self.assertGreaterEqual(m_lhr.planned_minutes(0), 0)
        self.assertIn(m_lhr.canteen_open(12 * 60), (True, False))


class Lon1Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_lon1.summary())
        self.assertGreaterEqual(m_lon1.planned_minutes(0), 0)
        self.assertIn(m_lon1.canteen_open(12 * 60), (True, False))


class Lon2Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_lon2.summary())
        self.assertGreaterEqual(m_lon2.planned_minutes(0), 0)
        self.assertIn(m_lon2.canteen_open(12 * 60), (True, False))


class Man1Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_man1.summary())
        self.assertGreaterEqual(m_man1.planned_minutes(0), 0)
        self.assertIn(m_man1.canteen_open(12 * 60), (True, False))


class Man2Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_man2.summary())
        self.assertGreaterEqual(m_man2.planned_minutes(0), 0)
        self.assertIn(m_man2.canteen_open(12 * 60), (True, False))


class Ncl1Test(unittest.TestCase):
    def test_profile(self):
        self.assertTrue(m_ncl1.summary())
        self.assertGreaterEqual(m_ncl1.planned_minutes(0), 0)
        self.assertIn(m_ncl1.canteen_open(12 * 60), (True, False))


if __name__ == "__main__":
    unittest.main()
