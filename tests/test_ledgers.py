"""Tests for payroll journal exports (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.integrations.ledgers import netsuite as m_netsuite
from paysuite.integrations.ledgers import oracle as m_oracle
from paysuite.integrations.ledgers import quickbooks as m_quickbooks
from paysuite.integrations.ledgers import sage as m_sage
from paysuite.integrations.ledgers import sunsystems as m_sunsystems
from paysuite.integrations.ledgers import workday as m_workday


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


class NetsuiteTest(unittest.TestCase):
    def setUp(self):
        self.staff = fixture_staff()

    def test_journal_balances(self):
        journal = m_netsuite.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        self.assertTrue(journal.balanced())
        self.assertGreater(len(journal.lines), 3)

    def test_render_header(self):
        journal = m_netsuite.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        out = m_netsuite.render(journal)
        self.assertEqual(out[0], m_netsuite.DELIMITER.join(m_netsuite.COLUMNS))
        self.assertEqual(len(out), len(journal.lines) + 1)

    def test_written_file_reads_back(self):
        journal = m_netsuite.build_journal(self.staff, date(2026, 4, 5).toordinal(), 8)
        handle, path = tempfile.mkstemp(suffix=".jnl")
        os.close(handle)
        try:
            m_netsuite.write(journal, path)
            self.assertEqual(m_netsuite.validate_file(path), [])
        finally:
            os.unlink(path)

    def test_reversal_cancels(self):
        journal = m_netsuite.build_journal(self.staff, date(2026, 4, 5).toordinal(), 9)
        reversal = m_netsuite.reverse(journal, 9)
        totals = m_netsuite.control_totals(journal)
        for account, amount in m_netsuite.control_totals(reversal).items():
            self.assertEqual(amount, -totals[account])

    def test_deductions_match_payslips(self):
        journal = m_netsuite.build_journal(self.staff, date(2026, 4, 5).toordinal(), 10)
        self.assertEqual(m_netsuite.compare_with_payslips(journal, self.staff), [])

    def test_every_centre_mapped(self):
        from paysuite.tables import cost_centres
        for code in cost_centres.all_codes():
            self.assertTrue(m_netsuite.department_for(code))

    def test_period_control(self):
        control = m_netsuite.PeriodControl(open_periods=["2026-04"])
        journal = m_netsuite.build_journal(self.staff, date(2026, 4, 5).toordinal(), 11)
        m_netsuite.check_postable(journal, control)
        control.lock("2026-04")
        with self.assertRaises(m_netsuite.LedgerError):
            m_netsuite.check_postable(journal, control)

    def test_intercompany_and_summary(self):
        self.assertTrue(m_netsuite.render_intercompany(self.staff)[0].startswith("INTERCOMPANY"))
        journal = m_netsuite.build_journal(self.staff, date(2026, 4, 5).toordinal(), 12)
        self.assertTrue(m_netsuite.account_summary(journal))
        self.assertLessEqual(len(m_netsuite.clean_memo("x" * 400)), m_netsuite.MEMO_LIMIT)

    def test_accrual(self):
        journal = m_netsuite.accrual(self.staff, date(2026, 3, 23).toordinal(), date(2026, 3, 24).toordinal(),
                               date(2026, 3, 31).toordinal(), 1)
        self.assertTrue(journal.balanced())


class OracleTest(unittest.TestCase):
    def setUp(self):
        self.staff = fixture_staff()

    def test_journal_balances(self):
        journal = m_oracle.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        self.assertTrue(journal.balanced())
        self.assertGreater(len(journal.lines), 3)

    def test_render_header(self):
        journal = m_oracle.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        out = m_oracle.render(journal)
        self.assertEqual(out[0], m_oracle.DELIMITER.join(m_oracle.COLUMNS))
        self.assertEqual(len(out), len(journal.lines) + 1)

    def test_written_file_reads_back(self):
        journal = m_oracle.build_journal(self.staff, date(2026, 4, 5).toordinal(), 8)
        handle, path = tempfile.mkstemp(suffix=".jnl")
        os.close(handle)
        try:
            m_oracle.write(journal, path)
            self.assertEqual(m_oracle.validate_file(path), [])
        finally:
            os.unlink(path)

    def test_reversal_cancels(self):
        journal = m_oracle.build_journal(self.staff, date(2026, 4, 5).toordinal(), 9)
        reversal = m_oracle.reverse(journal, 9)
        totals = m_oracle.control_totals(journal)
        for account, amount in m_oracle.control_totals(reversal).items():
            self.assertEqual(amount, -totals[account])

    def test_deductions_match_payslips(self):
        journal = m_oracle.build_journal(self.staff, date(2026, 4, 5).toordinal(), 10)
        self.assertEqual(m_oracle.compare_with_payslips(journal, self.staff), [])

    def test_every_centre_mapped(self):
        from paysuite.tables import cost_centres
        for code in cost_centres.all_codes():
            self.assertTrue(m_oracle.department_for(code))

    def test_period_control(self):
        control = m_oracle.PeriodControl(open_periods=["2026-04"])
        journal = m_oracle.build_journal(self.staff, date(2026, 4, 5).toordinal(), 11)
        m_oracle.check_postable(journal, control)
        control.lock("2026-04")
        with self.assertRaises(m_oracle.LedgerError):
            m_oracle.check_postable(journal, control)

    def test_intercompany_and_summary(self):
        self.assertTrue(m_oracle.render_intercompany(self.staff)[0].startswith("INTERCOMPANY"))
        journal = m_oracle.build_journal(self.staff, date(2026, 4, 5).toordinal(), 12)
        self.assertTrue(m_oracle.account_summary(journal))
        self.assertLessEqual(len(m_oracle.clean_memo("x" * 400)), m_oracle.MEMO_LIMIT)

    def test_accrual(self):
        journal = m_oracle.accrual(self.staff, date(2026, 3, 23).toordinal(), date(2026, 3, 24).toordinal(),
                               date(2026, 3, 31).toordinal(), 1)
        self.assertTrue(journal.balanced())


class QuickbooksTest(unittest.TestCase):
    def setUp(self):
        self.staff = fixture_staff()

    def test_journal_balances(self):
        journal = m_quickbooks.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        self.assertTrue(journal.balanced())
        self.assertGreater(len(journal.lines), 3)

    def test_render_header(self):
        journal = m_quickbooks.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        out = m_quickbooks.render(journal)
        self.assertEqual(out[0], m_quickbooks.DELIMITER.join(m_quickbooks.COLUMNS))
        self.assertEqual(len(out), len(journal.lines) + 1)

    def test_written_file_reads_back(self):
        journal = m_quickbooks.build_journal(self.staff, date(2026, 4, 5).toordinal(), 8)
        handle, path = tempfile.mkstemp(suffix=".jnl")
        os.close(handle)
        try:
            m_quickbooks.write(journal, path)
            self.assertEqual(m_quickbooks.validate_file(path), [])
        finally:
            os.unlink(path)

    def test_reversal_cancels(self):
        journal = m_quickbooks.build_journal(self.staff, date(2026, 4, 5).toordinal(), 9)
        reversal = m_quickbooks.reverse(journal, 9)
        totals = m_quickbooks.control_totals(journal)
        for account, amount in m_quickbooks.control_totals(reversal).items():
            self.assertEqual(amount, -totals[account])

    def test_deductions_match_payslips(self):
        journal = m_quickbooks.build_journal(self.staff, date(2026, 4, 5).toordinal(), 10)
        self.assertEqual(m_quickbooks.compare_with_payslips(journal, self.staff), [])

    def test_every_centre_mapped(self):
        from paysuite.tables import cost_centres
        for code in cost_centres.all_codes():
            self.assertTrue(m_quickbooks.department_for(code))

    def test_period_control(self):
        control = m_quickbooks.PeriodControl(open_periods=["2026-04"])
        journal = m_quickbooks.build_journal(self.staff, date(2026, 4, 5).toordinal(), 11)
        m_quickbooks.check_postable(journal, control)
        control.lock("2026-04")
        with self.assertRaises(m_quickbooks.LedgerError):
            m_quickbooks.check_postable(journal, control)

    def test_intercompany_and_summary(self):
        self.assertTrue(m_quickbooks.render_intercompany(self.staff)[0].startswith("INTERCOMPANY"))
        journal = m_quickbooks.build_journal(self.staff, date(2026, 4, 5).toordinal(), 12)
        self.assertTrue(m_quickbooks.account_summary(journal))
        self.assertLessEqual(len(m_quickbooks.clean_memo("x" * 400)), m_quickbooks.MEMO_LIMIT)

    def test_accrual(self):
        journal = m_quickbooks.accrual(self.staff, date(2026, 3, 23).toordinal(), date(2026, 3, 24).toordinal(),
                               date(2026, 3, 31).toordinal(), 1)
        self.assertTrue(journal.balanced())


class SageTest(unittest.TestCase):
    def setUp(self):
        self.staff = fixture_staff()

    def test_journal_balances(self):
        journal = m_sage.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        self.assertTrue(journal.balanced())
        self.assertGreater(len(journal.lines), 3)

    def test_render_header(self):
        journal = m_sage.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        out = m_sage.render(journal)
        self.assertEqual(out[0], m_sage.DELIMITER.join(m_sage.COLUMNS))
        self.assertEqual(len(out), len(journal.lines) + 1)

    def test_written_file_reads_back(self):
        journal = m_sage.build_journal(self.staff, date(2026, 4, 5).toordinal(), 8)
        handle, path = tempfile.mkstemp(suffix=".jnl")
        os.close(handle)
        try:
            m_sage.write(journal, path)
            self.assertEqual(m_sage.validate_file(path), [])
        finally:
            os.unlink(path)

    def test_reversal_cancels(self):
        journal = m_sage.build_journal(self.staff, date(2026, 4, 5).toordinal(), 9)
        reversal = m_sage.reverse(journal, 9)
        totals = m_sage.control_totals(journal)
        for account, amount in m_sage.control_totals(reversal).items():
            self.assertEqual(amount, -totals[account])

    def test_deductions_match_payslips(self):
        journal = m_sage.build_journal(self.staff, date(2026, 4, 5).toordinal(), 10)
        self.assertEqual(m_sage.compare_with_payslips(journal, self.staff), [])

    def test_every_centre_mapped(self):
        from paysuite.tables import cost_centres
        for code in cost_centres.all_codes():
            self.assertTrue(m_sage.department_for(code))

    def test_period_control(self):
        control = m_sage.PeriodControl(open_periods=["2026-04"])
        journal = m_sage.build_journal(self.staff, date(2026, 4, 5).toordinal(), 11)
        m_sage.check_postable(journal, control)
        control.lock("2026-04")
        with self.assertRaises(m_sage.LedgerError):
            m_sage.check_postable(journal, control)

    def test_intercompany_and_summary(self):
        self.assertTrue(m_sage.render_intercompany(self.staff)[0].startswith("INTERCOMPANY"))
        journal = m_sage.build_journal(self.staff, date(2026, 4, 5).toordinal(), 12)
        self.assertTrue(m_sage.account_summary(journal))
        self.assertLessEqual(len(m_sage.clean_memo("x" * 400)), m_sage.MEMO_LIMIT)

    def test_accrual(self):
        journal = m_sage.accrual(self.staff, date(2026, 3, 23).toordinal(), date(2026, 3, 24).toordinal(),
                               date(2026, 3, 31).toordinal(), 1)
        self.assertTrue(journal.balanced())


class SunsystemsTest(unittest.TestCase):
    def setUp(self):
        self.staff = fixture_staff()

    def test_journal_balances(self):
        journal = m_sunsystems.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        self.assertTrue(journal.balanced())
        self.assertGreater(len(journal.lines), 3)

    def test_render_header(self):
        journal = m_sunsystems.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        out = m_sunsystems.render(journal)
        self.assertEqual(out[0], m_sunsystems.DELIMITER.join(m_sunsystems.COLUMNS))
        self.assertEqual(len(out), len(journal.lines) + 1)

    def test_written_file_reads_back(self):
        journal = m_sunsystems.build_journal(self.staff, date(2026, 4, 5).toordinal(), 8)
        handle, path = tempfile.mkstemp(suffix=".jnl")
        os.close(handle)
        try:
            m_sunsystems.write(journal, path)
            self.assertEqual(m_sunsystems.validate_file(path), [])
        finally:
            os.unlink(path)

    def test_reversal_cancels(self):
        journal = m_sunsystems.build_journal(self.staff, date(2026, 4, 5).toordinal(), 9)
        reversal = m_sunsystems.reverse(journal, 9)
        totals = m_sunsystems.control_totals(journal)
        for account, amount in m_sunsystems.control_totals(reversal).items():
            self.assertEqual(amount, -totals[account])

    def test_deductions_match_payslips(self):
        journal = m_sunsystems.build_journal(self.staff, date(2026, 4, 5).toordinal(), 10)
        self.assertEqual(m_sunsystems.compare_with_payslips(journal, self.staff), [])

    def test_every_centre_mapped(self):
        from paysuite.tables import cost_centres
        for code in cost_centres.all_codes():
            self.assertTrue(m_sunsystems.department_for(code))

    def test_period_control(self):
        control = m_sunsystems.PeriodControl(open_periods=["2026-04"])
        journal = m_sunsystems.build_journal(self.staff, date(2026, 4, 5).toordinal(), 11)
        m_sunsystems.check_postable(journal, control)
        control.lock("2026-04")
        with self.assertRaises(m_sunsystems.LedgerError):
            m_sunsystems.check_postable(journal, control)

    def test_intercompany_and_summary(self):
        self.assertTrue(m_sunsystems.render_intercompany(self.staff)[0].startswith("INTERCOMPANY"))
        journal = m_sunsystems.build_journal(self.staff, date(2026, 4, 5).toordinal(), 12)
        self.assertTrue(m_sunsystems.account_summary(journal))
        self.assertLessEqual(len(m_sunsystems.clean_memo("x" * 400)), m_sunsystems.MEMO_LIMIT)

    def test_accrual(self):
        journal = m_sunsystems.accrual(self.staff, date(2026, 3, 23).toordinal(), date(2026, 3, 24).toordinal(),
                               date(2026, 3, 31).toordinal(), 1)
        self.assertTrue(journal.balanced())


class WorkdayTest(unittest.TestCase):
    def setUp(self):
        self.staff = fixture_staff()

    def test_journal_balances(self):
        journal = m_workday.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        self.assertTrue(journal.balanced())
        self.assertGreater(len(journal.lines), 3)

    def test_render_header(self):
        journal = m_workday.build_journal(self.staff, date(2026, 4, 5).toordinal(), 7)
        out = m_workday.render(journal)
        self.assertEqual(out[0], m_workday.DELIMITER.join(m_workday.COLUMNS))
        self.assertEqual(len(out), len(journal.lines) + 1)

    def test_written_file_reads_back(self):
        journal = m_workday.build_journal(self.staff, date(2026, 4, 5).toordinal(), 8)
        handle, path = tempfile.mkstemp(suffix=".jnl")
        os.close(handle)
        try:
            m_workday.write(journal, path)
            self.assertEqual(m_workday.validate_file(path), [])
        finally:
            os.unlink(path)

    def test_reversal_cancels(self):
        journal = m_workday.build_journal(self.staff, date(2026, 4, 5).toordinal(), 9)
        reversal = m_workday.reverse(journal, 9)
        totals = m_workday.control_totals(journal)
        for account, amount in m_workday.control_totals(reversal).items():
            self.assertEqual(amount, -totals[account])

    def test_deductions_match_payslips(self):
        journal = m_workday.build_journal(self.staff, date(2026, 4, 5).toordinal(), 10)
        self.assertEqual(m_workday.compare_with_payslips(journal, self.staff), [])

    def test_every_centre_mapped(self):
        from paysuite.tables import cost_centres
        for code in cost_centres.all_codes():
            self.assertTrue(m_workday.department_for(code))

    def test_period_control(self):
        control = m_workday.PeriodControl(open_periods=["2026-04"])
        journal = m_workday.build_journal(self.staff, date(2026, 4, 5).toordinal(), 11)
        m_workday.check_postable(journal, control)
        control.lock("2026-04")
        with self.assertRaises(m_workday.LedgerError):
            m_workday.check_postable(journal, control)

    def test_intercompany_and_summary(self):
        self.assertTrue(m_workday.render_intercompany(self.staff)[0].startswith("INTERCOMPANY"))
        journal = m_workday.build_journal(self.staff, date(2026, 4, 5).toordinal(), 12)
        self.assertTrue(m_workday.account_summary(journal))
        self.assertLessEqual(len(m_workday.clean_memo("x" * 400)), m_workday.MEMO_LIMIT)

    def test_accrual(self):
        journal = m_workday.accrual(self.staff, date(2026, 3, 23).toordinal(), date(2026, 3, 24).toordinal(),
                               date(2026, 3, 31).toordinal(), 1)
        self.assertTrue(journal.balanced())


if __name__ == "__main__":
    unittest.main()
