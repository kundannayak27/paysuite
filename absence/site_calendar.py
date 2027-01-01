"""Absence calendar for one site.

A calendar is built from a Ledger for a date range and answers "who is off on day X" without scanning
every request each time. Pending requests (SUBMITTED, QUERIED) are shown separately from approved ones
so managers can see what they are about to commit to.

Rendering functions return lists of text lines. ``ics_text`` returns a string in the old iCalendar
flavour the site noticeboard PCs read; it is only written to a file by the caller.
"""

import calendar as _calendar
from datetime import date

from paysuite.absence import bank_holidays, states
from paysuite.absence.notices import pad, plural
from paysuite.core.dates import day_text, week_commencing, weekday
from paysuite.tables import sites as site_tables

PENDING = frozenset([states.SUBMITTED, states.QUERIED])
_MARK_OFF = "#"
_MARK_PENDING = "?"
_MARK_HOLIDAY = "B"
_MARK_REST = "."
_MARK_FREE = " "


class DayEntry(object):
    __slots__ = ("day", "off", "pending", "holiday", "working")

    def __init__(self, day):
        self.day = day
        self.off = []         # staff numbers, approved/taken
        self.pending = []     # staff numbers
        self.holiday = False
        self.working = 0      # staff whose pattern works the day and who are not off

    def __repr__(self):
        return "<DayEntry %s off=%d pending=%d>" % (day_text(self.day), len(self.off), len(self.pending))


class SiteCalendar(object):
    def __init__(self, ledger, site, first, last):
        self.ledger = ledger
        self.site = site
        self.first = first
        self.last = last
        self.region = bank_holidays.region_for_site(site)
        self.staff = ledger.staff_at_site(site)
        self._days = {}
        self._build()

    # -- building ------------------------------------------------------------------------------
    def _build(self):
        holidays = set(bank_holidays.holidays_between(self.first, self.last, self.region))
        for d in range(self.first, self.last + 1):
            entry = DayEntry(d)
            entry.holiday = d in holidays
            self._days[d] = entry
        numbers = set(e.number for e in self.staff)
        for req in self.ledger.requests:
            if req.employee not in numbers:
                continue
            if req.last < self.first or req.first > self.last:
                continue
            if req.state in states.OFF_STATES:
                bucket = "off"
            elif req.state in PENDING:
                bucket = "pending"
            else:
                continue
            emp = self.ledger.employee(req.employee)
            for d in range(max(req.first, self.first), min(req.last, self.last) + 1):
                if not emp.pattern.works_on(d):
                    continue
                if self._days[d].holiday:
                    continue
                getattr(self._days[d], bucket).append(req.employee)
        for d, entry in self._days.items():
            if entry.holiday:
                continue
            for emp in self.staff:
                if emp.start and emp.start > d:
                    continue
                if emp.leave and emp.leave < d:
                    continue
                if emp.pattern.works_on(d) and emp.number not in entry.off:
                    entry.working += 1

    # -- queries ---------------------------------------------------------------------------------
    def day(self, d):
        return self._days[d]

    def off_on(self, d):
        return sorted(set(self._days[d].off))

    def pending_on(self, d):
        return sorted(set(self._days[d].pending))

    def headcount_off(self, d):
        return len(set(self._days[d].off))

    def busiest(self, top=5):
        """Days with most people off: list of (count, day)."""
        rows = []
        for d, entry in self._days.items():
            n = len(set(entry.off))
            if n:
                rows.append((n, d))
        rows.sort(key=lambda r: (-r[0], r[1]))
        return rows[:top]

    def over_limit(self, percent=20):
        """Days where more than ``percent`` of the site's staff are off. Returns list of days."""
        if not self.staff:
            return []
        limit = max(1, len(self.staff) * percent // 100)
        return [d for d in sorted(self._days) if len(set(self._days[d].off)) > limit]

    def free_run(self, length, start=None):
        """First run of ``length`` consecutive weekdays with nobody off and no holiday, or None.

        Used by the 'suggest a date' button on the booking page.
        """
        d = start if start is not None else self.first
        run_start = None
        run = 0
        while d <= self.last:
            entry = self._days[d]
            ok = weekday(d) < 5 and not entry.holiday and not entry.off
            if ok:
                if run == 0:
                    run_start = d
                run += 1
                if run >= length:
                    return run_start
            elif weekday(d) < 5:
                run = 0
            d += 1
        return None

    def person_days_off(self, number):
        return sum(1 for e in self._days.values() if number in e.off)

    # -- rendering -------------------------------------------------------------------------------
    def month_lines(self, year, month):
        """One line per member of staff, one column per day, plus a header with day numbers."""
        first = date(year, month, 1).toordinal()
        ndays = _calendar.monthrange(year, month)[1]
        last = first + ndays - 1
        if first < self.first or last > self.last:
            raise ValueError("month outside the calendar range")
        head = site_tables.SITE_NAMES.get(self.site, self.site)
        lines = ["%s  %s %d" % (head, _calendar.month_name[month], year)]
        lines.append(pad("", 18) + "".join(str(d % 10) for d in range(1, ndays + 1)))
        lines.append(pad("", 18) + "".join("MTWTFSS"[weekday(first + i)] for i in range(ndays)))
        for emp in self.staff:
            cells = []
            for i in range(ndays):
                d = first + i
                entry = self._days[d]
                if emp.number in entry.off:
                    cells.append(_MARK_OFF)
                elif emp.number in entry.pending:
                    cells.append(_MARK_PENDING)
                elif entry.holiday:
                    cells.append(_MARK_HOLIDAY)
                elif not emp.pattern.works_on(d):
                    cells.append(_MARK_REST)
                else:
                    cells.append(_MARK_FREE)
            lines.append(pad("%s %s" % (emp.number, emp.name), 18) + "".join(cells))
        lines.append(pad("off", 18) + "".join(_count_char(self.headcount_off(first + i)) for i in range(ndays)))
        return lines

    def week_lines(self, any_day):
        """The pay week (Monday to Sunday) containing ``any_day`` as a short list."""
        monday = week_commencing(any_day)
        lines = ["Week commencing %s -- %s" % (day_text(monday), self.site)]
        for i in range(7):
            d = monday + i
            if d < self.first or d > self.last:
                lines.append("%s  (outside calendar)" % day_text(d))
                continue
            entry = self._days[d]
            who = ", ".join(self.off_on(d)) or "-"
            tag = " BANK HOLIDAY" if entry.holiday else ""
            lines.append("%s %s  off: %s%s" % (day_text(d), "MTWTFSS"[i], who, tag))
        return lines

    def summary_line(self):
        n_off = sum(len(set(e.off)) for e in self._days.values())
        n_pend = sum(len(set(e.pending)) for e in self._days.values())
        return "%s: %s off, %s pending, %s staff" % (self.site, plural(n_off, "person-day"),
                                                     plural(n_pend, "pending person-day"), len(self.staff))


def _count_char(n):
    if n == 0:
        return " "
    if n < 10:
        return str(n)
    return "+"


def build_all(ledger, first, last):
    """A SiteCalendar for every site that has staff in the ledger."""
    sites = sorted(set(e.site for e in ledger.employees.values()))
    return dict((s, SiteCalendar(ledger, s, first, last)) for s in sites)


def ics_text(calendar_obj, only_pending=False):
    """Old-style iCalendar text, one all-day event per person per run of days."""
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//paysuite absence//EN"]
    seen = set()
    for req in calendar_obj.ledger.requests:
        emp = calendar_obj.ledger.employee(req.employee)
        if emp.site != calendar_obj.site:
            continue
        wanted = PENDING if only_pending else states.OFF_STATES
        if req.state not in wanted or req.rid in seen:
            continue
        seen.add(req.rid)
        out.append("BEGIN:VEVENT")
        out.append("UID:%s@paysuite" % req.rid)
        out.append("DTSTART;VALUE=DATE:%s" % day_text(req.first).replace("-", ""))
        out.append("DTEND;VALUE=DATE:%s" % day_text(req.last + 1).replace("-", ""))
        out.append("SUMMARY:%s %s" % (emp.name, req.type_code))
        out.append("END:VEVENT")
    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n"


def overlap_between_sites(cal_a, cal_b):
    """Days on which both sites have the same number or more people off than ``busy`` (3). Rough guide only."""
    first = max(cal_a.first, cal_b.first)
    last = min(cal_a.last, cal_b.last)
    return [d for d in range(first, last + 1) if cal_a.headcount_off(d) >= 3 and cal_b.headcount_off(d) >= 3]
