"""Tests for clocking terminal adapters (one class per module)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.integrations.terminals import chronotrak as m_chronotrak
from paysuite.integrations.terminals import clockwise as m_clockwise
from paysuite.integrations.terminals import kronos as m_kronos
from paysuite.integrations.terminals import paxton as m_paxton
from paysuite.integrations.terminals import timeguard as m_timeguard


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


class ChronotrakTest(unittest.TestCase):
    def punch(self, badge, event, text):
        when = datetime.strptime(text, "%Y-%m-%d %H:%M")
        return m_chronotrak.Punch(badge, event, when, "MAN1", "")

    def test_pairing_and_merge(self):
        report = m_chronotrak.AdapterReport()
        punches = [self.punch("0001044", m_chronotrak.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_chronotrak.OUT_EVENT, "2026-03-24 12:00"),
                   self.punch("0001044", m_chronotrak.IN_EVENT, "2026-03-24 12:02"),
                   self.punch("0001044", m_chronotrak.OUT_EVENT, "2026-03-24 16:00"),
                   self.punch("0002210", m_chronotrak.OUT_EVENT, "2026-03-24 09:00")]
        shifts = m_chronotrak.pair_punches(punches, report)
        self.assertEqual(len(shifts), 1)
        self.assertEqual(len(report.unpaired), 1)

    def test_timesheet_lines(self):
        start = datetime(2026, 3, 24, 8, 0)
        end = datetime(2026, 3, 24, 16, 0)
        lines = m_chronotrak.to_timesheet([("0001044", "MAN1", start, end)], {"0001044": "B1"}, {"0001044": "2126"})
        self.assertEqual(lines[0], helpers.HEADER)
        self.assertIn(",E1044,B1,2026-03-24 08:00,2026-03-24 16:00,MAN1,2126,0", lines[1])

    def test_bounces_suppressed(self):
        punches = [self.punch("0001044", m_chronotrak.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_chronotrak.IN_EVENT, "2026-03-24 08:00")]
        self.assertEqual(len(m_chronotrak.suppress_bounces(punches)), 1)

    def test_status_codes(self):
        code = sorted(m_chronotrak.STATUS_CODES)[0]
        counts = m_chronotrak.status_summary(["!%s x" % code] * 3)
        self.assertEqual(counts, {code: 3})
        self.assertEqual(m_chronotrak.needs_engineer(counts), [] if code in m_chronotrak.RETRYABLE else [code])

    def test_archive_round_trip(self):
        shift_tuple = ("0001044", "MAN1", datetime(2026, 3, 24, 8, 0), datetime(2026, 3, 24, 16, 0))
        self.assertEqual(m_chronotrak.read_archive(m_chronotrak.archive([shift_tuple])), [shift_tuple])

    def test_firmware(self):
        self.assertTrue(m_chronotrak.firmware_ok(m_chronotrak.MINIMUM_FIRMWARE))
        self.assertEqual(m_chronotrak.outdated_terminals({"T1": "0.0.1"}), ["T1"])

    def test_auto_close(self):
        report = m_chronotrak.AdapterReport()
        report.unpaired.append(self.punch("0001044", m_chronotrak.IN_EVENT, "2026-03-24 08:00"))
        closed = m_chronotrak.auto_close(report)
        self.assertEqual(len(m_chronotrak.supervisor_sheet(closed)), 3)


class ClockwiseTest(unittest.TestCase):
    def punch(self, badge, event, text):
        when = datetime.strptime(text, "%Y-%m-%d %H:%M")
        return m_clockwise.Punch(badge, event, when, "MAN1", "")

    def test_pairing_and_merge(self):
        report = m_clockwise.AdapterReport()
        punches = [self.punch("0001044", m_clockwise.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_clockwise.OUT_EVENT, "2026-03-24 12:00"),
                   self.punch("0001044", m_clockwise.IN_EVENT, "2026-03-24 12:02"),
                   self.punch("0001044", m_clockwise.OUT_EVENT, "2026-03-24 16:00"),
                   self.punch("0002210", m_clockwise.OUT_EVENT, "2026-03-24 09:00")]
        shifts = m_clockwise.pair_punches(punches, report)
        self.assertEqual(len(shifts), 1)
        self.assertEqual(len(report.unpaired), 1)

    def test_timesheet_lines(self):
        start = datetime(2026, 3, 24, 8, 0)
        end = datetime(2026, 3, 24, 16, 0)
        lines = m_clockwise.to_timesheet([("0001044", "MAN1", start, end)], {"0001044": "B1"}, {"0001044": "2126"})
        self.assertEqual(lines[0], helpers.HEADER)
        self.assertIn(",E1044,B1,2026-03-24 08:00,2026-03-24 16:00,MAN1,2126,0", lines[1])

    def test_bounces_suppressed(self):
        punches = [self.punch("0001044", m_clockwise.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_clockwise.IN_EVENT, "2026-03-24 08:00")]
        self.assertEqual(len(m_clockwise.suppress_bounces(punches)), 1)

    def test_status_codes(self):
        code = sorted(m_clockwise.STATUS_CODES)[0]
        counts = m_clockwise.status_summary(["!%s x" % code] * 3)
        self.assertEqual(counts, {code: 3})
        self.assertEqual(m_clockwise.needs_engineer(counts), [] if code in m_clockwise.RETRYABLE else [code])

    def test_archive_round_trip(self):
        shift_tuple = ("0001044", "MAN1", datetime(2026, 3, 24, 8, 0), datetime(2026, 3, 24, 16, 0))
        self.assertEqual(m_clockwise.read_archive(m_clockwise.archive([shift_tuple])), [shift_tuple])

    def test_firmware(self):
        self.assertTrue(m_clockwise.firmware_ok(m_clockwise.MINIMUM_FIRMWARE))
        self.assertEqual(m_clockwise.outdated_terminals({"T1": "0.0.1"}), ["T1"])

    def test_auto_close(self):
        report = m_clockwise.AdapterReport()
        report.unpaired.append(self.punch("0001044", m_clockwise.IN_EVENT, "2026-03-24 08:00"))
        closed = m_clockwise.auto_close(report)
        self.assertEqual(len(m_clockwise.supervisor_sheet(closed)), 3)


class KronosTest(unittest.TestCase):
    def punch(self, badge, event, text):
        when = datetime.strptime(text, "%Y-%m-%d %H:%M")
        return m_kronos.Punch(badge, event, when, "MAN1", "")

    def test_pairing_and_merge(self):
        report = m_kronos.AdapterReport()
        punches = [self.punch("0001044", m_kronos.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_kronos.OUT_EVENT, "2026-03-24 12:00"),
                   self.punch("0001044", m_kronos.IN_EVENT, "2026-03-24 12:02"),
                   self.punch("0001044", m_kronos.OUT_EVENT, "2026-03-24 16:00"),
                   self.punch("0002210", m_kronos.OUT_EVENT, "2026-03-24 09:00")]
        shifts = m_kronos.pair_punches(punches, report)
        self.assertEqual(len(shifts), 1)
        self.assertEqual(len(report.unpaired), 1)

    def test_timesheet_lines(self):
        start = datetime(2026, 3, 24, 8, 0)
        end = datetime(2026, 3, 24, 16, 0)
        lines = m_kronos.to_timesheet([("0001044", "MAN1", start, end)], {"0001044": "B1"}, {"0001044": "2126"})
        self.assertEqual(lines[0], helpers.HEADER)
        self.assertIn(",E1044,B1,2026-03-24 08:00,2026-03-24 16:00,MAN1,2126,0", lines[1])

    def test_bounces_suppressed(self):
        punches = [self.punch("0001044", m_kronos.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_kronos.IN_EVENT, "2026-03-24 08:00")]
        self.assertEqual(len(m_kronos.suppress_bounces(punches)), 1)

    def test_status_codes(self):
        code = sorted(m_kronos.STATUS_CODES)[0]
        counts = m_kronos.status_summary(["!%s x" % code] * 3)
        self.assertEqual(counts, {code: 3})
        self.assertEqual(m_kronos.needs_engineer(counts), [] if code in m_kronos.RETRYABLE else [code])

    def test_archive_round_trip(self):
        shift_tuple = ("0001044", "MAN1", datetime(2026, 3, 24, 8, 0), datetime(2026, 3, 24, 16, 0))
        self.assertEqual(m_kronos.read_archive(m_kronos.archive([shift_tuple])), [shift_tuple])

    def test_firmware(self):
        self.assertTrue(m_kronos.firmware_ok(m_kronos.MINIMUM_FIRMWARE))
        self.assertEqual(m_kronos.outdated_terminals({"T1": "0.0.1"}), ["T1"])

    def test_auto_close(self):
        report = m_kronos.AdapterReport()
        report.unpaired.append(self.punch("0001044", m_kronos.IN_EVENT, "2026-03-24 08:00"))
        closed = m_kronos.auto_close(report)
        self.assertEqual(len(m_kronos.supervisor_sheet(closed)), 3)


class PaxtonTest(unittest.TestCase):
    def punch(self, badge, event, text):
        when = datetime.strptime(text, "%Y-%m-%d %H:%M")
        return m_paxton.Punch(badge, event, when, "MAN1", "")

    def test_pairing_and_merge(self):
        report = m_paxton.AdapterReport()
        punches = [self.punch("0001044", m_paxton.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_paxton.OUT_EVENT, "2026-03-24 12:00"),
                   self.punch("0001044", m_paxton.IN_EVENT, "2026-03-24 12:02"),
                   self.punch("0001044", m_paxton.OUT_EVENT, "2026-03-24 16:00"),
                   self.punch("0002210", m_paxton.OUT_EVENT, "2026-03-24 09:00")]
        shifts = m_paxton.pair_punches(punches, report)
        self.assertEqual(len(shifts), 1)
        self.assertEqual(len(report.unpaired), 1)

    def test_timesheet_lines(self):
        start = datetime(2026, 3, 24, 8, 0)
        end = datetime(2026, 3, 24, 16, 0)
        lines = m_paxton.to_timesheet([("0001044", "MAN1", start, end)], {"0001044": "B1"}, {"0001044": "2126"})
        self.assertEqual(lines[0], helpers.HEADER)
        self.assertIn(",E1044,B1,2026-03-24 08:00,2026-03-24 16:00,MAN1,2126,0", lines[1])

    def test_bounces_suppressed(self):
        punches = [self.punch("0001044", m_paxton.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_paxton.IN_EVENT, "2026-03-24 08:00")]
        self.assertEqual(len(m_paxton.suppress_bounces(punches)), 1)

    def test_status_codes(self):
        code = sorted(m_paxton.STATUS_CODES)[0]
        counts = m_paxton.status_summary(["!%s x" % code] * 3)
        self.assertEqual(counts, {code: 3})
        self.assertEqual(m_paxton.needs_engineer(counts), [] if code in m_paxton.RETRYABLE else [code])

    def test_archive_round_trip(self):
        shift_tuple = ("0001044", "MAN1", datetime(2026, 3, 24, 8, 0), datetime(2026, 3, 24, 16, 0))
        self.assertEqual(m_paxton.read_archive(m_paxton.archive([shift_tuple])), [shift_tuple])

    def test_firmware(self):
        self.assertTrue(m_paxton.firmware_ok(m_paxton.MINIMUM_FIRMWARE))
        self.assertEqual(m_paxton.outdated_terminals({"T1": "0.0.1"}), ["T1"])

    def test_auto_close(self):
        report = m_paxton.AdapterReport()
        report.unpaired.append(self.punch("0001044", m_paxton.IN_EVENT, "2026-03-24 08:00"))
        closed = m_paxton.auto_close(report)
        self.assertEqual(len(m_paxton.supervisor_sheet(closed)), 3)


class TimeguardTest(unittest.TestCase):
    def punch(self, badge, event, text):
        when = datetime.strptime(text, "%Y-%m-%d %H:%M")
        return m_timeguard.Punch(badge, event, when, "MAN1", "")

    def test_pairing_and_merge(self):
        report = m_timeguard.AdapterReport()
        punches = [self.punch("0001044", m_timeguard.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_timeguard.OUT_EVENT, "2026-03-24 12:00"),
                   self.punch("0001044", m_timeguard.IN_EVENT, "2026-03-24 12:02"),
                   self.punch("0001044", m_timeguard.OUT_EVENT, "2026-03-24 16:00"),
                   self.punch("0002210", m_timeguard.OUT_EVENT, "2026-03-24 09:00")]
        shifts = m_timeguard.pair_punches(punches, report)
        self.assertEqual(len(shifts), 1)
        self.assertEqual(len(report.unpaired), 1)

    def test_timesheet_lines(self):
        start = datetime(2026, 3, 24, 8, 0)
        end = datetime(2026, 3, 24, 16, 0)
        lines = m_timeguard.to_timesheet([("0001044", "MAN1", start, end)], {"0001044": "B1"}, {"0001044": "2126"})
        self.assertEqual(lines[0], helpers.HEADER)
        self.assertIn(",E1044,B1,2026-03-24 08:00,2026-03-24 16:00,MAN1,2126,0", lines[1])

    def test_bounces_suppressed(self):
        punches = [self.punch("0001044", m_timeguard.IN_EVENT, "2026-03-24 08:00"),
                   self.punch("0001044", m_timeguard.IN_EVENT, "2026-03-24 08:00")]
        self.assertEqual(len(m_timeguard.suppress_bounces(punches)), 1)

    def test_status_codes(self):
        code = sorted(m_timeguard.STATUS_CODES)[0]
        counts = m_timeguard.status_summary(["!%s x" % code] * 3)
        self.assertEqual(counts, {code: 3})
        self.assertEqual(m_timeguard.needs_engineer(counts), [] if code in m_timeguard.RETRYABLE else [code])

    def test_archive_round_trip(self):
        shift_tuple = ("0001044", "MAN1", datetime(2026, 3, 24, 8, 0), datetime(2026, 3, 24, 16, 0))
        self.assertEqual(m_timeguard.read_archive(m_timeguard.archive([shift_tuple])), [shift_tuple])

    def test_firmware(self):
        self.assertTrue(m_timeguard.firmware_ok(m_timeguard.MINIMUM_FIRMWARE))
        self.assertEqual(m_timeguard.outdated_terminals({"T1": "0.0.1"}), ["T1"])

    def test_auto_close(self):
        report = m_timeguard.AdapterReport()
        report.unpaired.append(self.punch("0001044", m_timeguard.IN_EVENT, "2026-03-24 08:00"))
        closed = m_timeguard.auto_close(report)
        self.assertEqual(len(m_timeguard.supervisor_sheet(closed)), 3)


if __name__ == "__main__":
    unittest.main()
