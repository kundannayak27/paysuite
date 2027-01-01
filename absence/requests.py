"""Absence requests and the book that holds them.

An ``AbsenceRequest`` covers an inclusive range of days. The first and last day may be half days
(AM only or PM only); everything in between is a full day. ``hours`` is worked out from the
employee's pattern when the request is built and refreshed by ``recalc`` if the range changes.

Hours rules:
  * days the pattern does not work are free (no hours)
  * bank holidays are free for people who would have worked them: the holiday is the day off
  * a half day is half that day's contracted hours, rounded down to the quarter hour
  * sickness counts working days only as well; the calendar-day run length is kept separately in
    ``run_days`` because the evidence rule (7 days) is in calendar days.
"""

from paysuite.absence import abs_types, bank_holidays, states
from paysuite.absence.states import BadDateRange, OverlapError
from paysuite.absence.notices import range_text, hours_text
from paysuite.core.dates import day_text, weekday


def _part_hours(full_hours, part):
    if part == states.FULL_DAY:
        return full_hours
    half = full_hours // 2
    return half - (half % 25)


class AbsenceRequest(object):
    def __init__(self, rid, employee, type_code, first, last, part_first=states.FULL_DAY,
                 part_last=states.FULL_DAY, source=states.SRC_INTRANET, note=""):
        if last < first:
            raise BadDateRange("request ends before it starts", first=day_text(first), last=day_text(last))
        self.rid = rid
        self.employee = employee
        self.type_code = abs_types.get_type(type_code).code
        self.first = first
        self.last = last
        self.part_first = part_first
        self.part_last = part_last
        self.source = source
        self.note = note
        self.state = states.DRAFT
        self.hours = 0
        self.working_days = 0          # hundredths of a day
        self.run_days = last - first + 1
        self.history = []              # (state, who, role, text)
        self.decided_by = None
        self.query_text = ""
        self.evidence = False          # paperwork received
        self.created_on = first        # overwritten by the book; first is a safe default
        self.rtw_state = states.RTW_NOT_NEEDED

    # -- derived ---------------------------------------------------------------------------------
    @property
    def type(self):
        return abs_types.get_type(self.type_code)

    def days(self):
        """Every day ordinal in the range."""
        return range(self.first, self.last + 1)

    def is_half_day(self):
        return self.first == self.last and (self.part_first != states.FULL_DAY or self.part_last != states.FULL_DAY)

    def overlaps(self, other):
        return self.first <= other.last and other.first <= self.last

    def covers(self, day):
        return self.first <= day <= self.last

    def recalc(self, pattern, region):
        """Work out hours and working-day count. Returns the hours."""
        hrs = 0
        days100 = 0
        for d in self.days():
            full = pattern.hours_on(d)
            if full == 0:
                continue
            if bank_holidays.is_bank_holiday(d, region):
                continue
            part = states.FULL_DAY
            if d == self.first:
                part = self.part_first
            if d == self.last and self.last != self.first:
                part = self.part_last if self.part_last != states.FULL_DAY else part
            if d == self.last and self.last == self.first and self.part_last != states.FULL_DAY:
                part = self.part_last
            hrs += _part_hours(full, part)
            days100 += states.DAY_PART_FRACTION[part]
        self.hours = hrs
        self.working_days = days100
        self.run_days = self.last - self.first + 1
        return hrs

    def push(self, state, who, role, text=""):
        self.history.append((state, who, role, text))
        self.state = state

    def label(self):
        return "%s %s %s %s" % (self.rid, self.employee, self.type_code, range_text(self.first, self.last))

    def __repr__(self):
        return "<AbsenceRequest %s %s %s %s>" % (self.rid, self.employee, self.type_code, self.state)


class RequestBook(object):
    """Create and look up requests in a Ledger."""

    def __init__(self, ledger):
        self.ledger = ledger

    def build(self, number, type_code, first, last, part_first=states.FULL_DAY, part_last=states.FULL_DAY,
              source=states.SRC_INTRANET, note="", created_on=None):
        emp = self.ledger.employee(number)
        if emp is None:
            raise BadDateRange("unknown employee", employee=number)
        req = AbsenceRequest(self.ledger.new_id(), number, type_code, first, last, part_first, part_last,
                             source, note)
        if created_on is not None:
            req.created_on = created_on
        req.recalc(emp.pattern, bank_holidays.region_for_site(emp.site))
        return req

    def live_for(self, number):
        """Requests that still block the calendar: anything not rejected, cancelled or lapsed."""
        dead = (states.REJECTED, states.CANCELLED, states.LAPSED)
        return [r for r in self.ledger.requests if r.employee == number and r.state not in dead]

    def clashes(self, req):
        out = []
        for other in self.live_for(req.employee):
            if other is req:
                continue
            if not req.overlaps(other):
                continue
            if _half_days_dovetail(req, other):
                continue
            out.append(other)
        return out

    def add(self, req):
        clash = self.clashes(req)
        if clash:
            raise OverlapError("request overlaps an existing one", with_=clash[0].rid)
        self.ledger.requests.append(req)
        self.ledger.note(req.employee, "request added", req.rid)
        return req

    def by_state(self, state):
        return [r for r in self.ledger.requests if r.state == state]

    def in_range(self, first, last, number=None):
        out = []
        for r in self.ledger.requests:
            if number is not None and r.employee != number:
                continue
            if r.first <= last and first <= r.last:
                out.append(r)
        return sorted(out, key=lambda r: (r.first, r.employee, r.rid))

    def awaiting(self, manager_number):
        mine = set(e.number for e in self.ledger.reports_of(manager_number))
        out = [r for r in self.ledger.requests
               if r.employee in mine and r.state in (states.SUBMITTED, states.CANCEL_REQ)]
        return sorted(out, key=lambda r: (r.first, r.rid))

    def split_at(self, req, day):
        """Split a request so that ``day`` starts the second part. Returns (a, b); both stay in the book.

        Used when HR cuts a sickness spell at the end of a tax month. The second part inherits the state.
        """
        if not (req.first < day <= req.last):
            raise BadDateRange("split day outside request", day=day_text(day))
        emp = self.ledger.employee(req.employee)
        region = bank_holidays.region_for_site(emp.site)
        second = AbsenceRequest(self.ledger.new_id(), req.employee, req.type_code, day, req.last,
                                states.FULL_DAY, req.part_last, req.source, req.note)
        second.state = req.state
        second.history = list(req.history)
        second.evidence = req.evidence
        second.created_on = req.created_on
        req.last = day - 1
        req.part_last = states.FULL_DAY
        req.recalc(emp.pattern, region)
        second.recalc(emp.pattern, region)
        self.ledger.requests.append(second)
        return req, second


def _half_days_dovetail(a, b):
    """True when two single-boundary requests share one day as AM and PM halves."""
    if a.last == b.first and a.part_last == states.AM_ONLY and b.part_first == states.PM_ONLY:
        return a.first != b.first or a.part_first == states.AM_ONLY
    if b.last == a.first and b.part_last == states.AM_ONLY and a.part_first == states.PM_ONLY:
        return b.first != a.first or b.part_first == states.AM_ONLY
    return False


def describe(req):
    """One-line description for lists."""
    return "%-8s %-6s %-5s %s  %s h  %s" % (req.rid, req.employee, req.type_code,
                                             range_text(req.first, req.last), hours_text(req.hours),
                                             states.state_name(req.state))


def weekday_name(day):
    return ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[weekday(day)]
