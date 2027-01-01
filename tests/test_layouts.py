"""Tests for old print layouts (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.reports.layouts import costing_by_site as m_costing_by_site
from paysuite.reports.layouts import exceptions_manager as m_exceptions_manager
from paysuite.reports.layouts import export_audit as m_export_audit
from paysuite.reports.layouts import payslip_email as m_payslip_email
from paysuite.reports.layouts import payslip_laser as m_payslip_laser
from paysuite.reports.layouts import register_wide as m_register_wide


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


class CostingBySiteTest(unittest.TestCase):
    def test_render(self):
        pages = m_costing_by_site.render(fixture_staff(), [])
        self.assertTrue(pages)
        self.assertTrue(all(len(page) <= m_costing_by_site.PAGE_LENGTH for page in pages))


class ExceptionsManagerTest(unittest.TestCase):
    def test_render(self):
        pages = m_exceptions_manager.render(fixture_staff(), [])
        self.assertTrue(pages)
        self.assertTrue(all(len(page) <= m_exceptions_manager.PAGE_LENGTH for page in pages))


class ExportAuditTest(unittest.TestCase):
    def test_render(self):
        pages = m_export_audit.render(fixture_staff(), [])
        self.assertTrue(pages)
        self.assertTrue(all(len(page) <= m_export_audit.PAGE_LENGTH for page in pages))


class PayslipEmailTest(unittest.TestCase):
    def test_render(self):
        pages = m_payslip_email.render(fixture_staff(), [])
        self.assertTrue(pages)
        self.assertTrue(all(len(page) <= m_payslip_email.PAGE_LENGTH for page in pages))


class PayslipLaserTest(unittest.TestCase):
    def test_render(self):
        pages = m_payslip_laser.render(fixture_staff(), [])
        self.assertTrue(pages)
        self.assertTrue(all(len(page) <= m_payslip_laser.PAGE_LENGTH for page in pages))


class RegisterWideTest(unittest.TestCase):
    def test_render(self):
        pages = m_register_wide.render(fixture_staff(), [])
        self.assertTrue(pages)
        self.assertTrue(all(len(page) <= m_register_wide.PAGE_LENGTH for page in pages))


if __name__ == "__main__":
    unittest.main()
