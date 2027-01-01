"""Return-to-work interviews.

Every sickness spell needs an interview within ``DUE_WITHIN`` working days of the person coming back.
A booked interview that has not happened by the due date goes OVERDUE and shows on the site manager's
list. HR can waive one (long-term sickness handled through occupational health, for example).

An ``RtwRecord`` belongs to one request. The request's own ``rtw_state`` is kept in step with it so the
old intranet page, which only reads the request, still shows the right thing.
"""

from paysuite.absence import abs_types, states
from paysuite.absence.states import AbsenceError, RtwError
from paysuite.core.dates import day_text

DUE_WITHIN = 3          # working days after the return date
SHORT_SPELL_DAYS = 1    # one-day spells still need an interview (changed 2020; was 2+ days)
QUESTIONS = (
    ("reason", "Reason for absence given"),
    ("fit", "Employee states fit for normal duties"),
    ("adjust", "Adjustments or support discussed"),
    ("accident", "Work-related cause considered"),
    ("sign", "Employee signed the form"),
)


class RtwRecord(object):
    def __init__(self, rid, employee, return_day):
        self.rid = rid                  # the sickness request id
        self.employee = employee
        self.return_day = return_day    # first day back (a working day)
        self.due = None
        self.state = states.RTW_DUE
        self.booked_for = None
        self.held_on = None
        self.held_by = None
        self.answers = {}
        self.waiver = ""

    def __repr__(self):
        return "<Rtw %s %s %s>" % (self.rid, day_text(self.return_day), states.RTW_NAMES[self.state])


def return_day_for(emp, req):
    """First working day after the request ends."""
    return emp.pattern.next_working_day(req.last)


def due_day(emp, return_day):
    d = return_day
    left = DUE_WITHIN
    while left:
        d += 1
        if emp.pattern.works_on(d):
            left -= 1
    return d


class RtwDesk(object):
    def __init__(self, ledger):
        self.ledger = ledger

    def _by_request(self, rid):
        for rec in self.ledger.rtw:
            if rec.rid == rid:
                return rec
        return None

    def _sync(self, rec):
        req = self.ledger.find(rec.rid)
        if req is not None:
            req.rtw_state = rec.state

    def open_for(self, req):
        """Create the record for a finished sickness request. Idempotent. Returns the record or None."""
        if not req.type.rtw or req.state not in states.OFF_STATES:
            return None
        rec = self._by_request(req.rid)
        if rec is not None:
            return rec
        emp = self.ledger.employee(req.employee)
        if req.run_days <= 0 or (req.working_days // 100) < SHORT_SPELL_DAYS and req.working_days == 0:
            return None
        rec = RtwRecord(req.rid, req.employee, return_day_for(emp, req))
        rec.due = due_day(emp, rec.return_day)
        self.ledger.rtw.append(rec)
        self._sync(rec)
        return rec

    def sweep_new(self, today):
        """Open records for every sickness request that has ended before ``today``. Returns the new ones."""
        made = []
        for req in self.ledger.requests:
            if req.type_code != abs_types.SICK or req.state not in states.OFF_STATES:
                continue
            if req.last >= today:
                continue
            if self._by_request(req.rid) is None:
                rec = self.open_for(req)
                if rec is not None:
                    made.append(rec)
        return made

    def book(self, rid, day, by):
        rec = self._need(rid)
        if rec.state in (states.RTW_DONE, states.RTW_WAIVED):
            raise RtwError("interview already closed", rid=rid)
        if day < rec.return_day:
            raise RtwError("cannot hold the interview before they are back", rid=rid)
        rec.booked_for = day
        rec.held_by = by
        rec.state = states.RTW_BOOKED
        self._sync(rec)
        return rec

    def complete(self, rid, day, by, answers):
        rec = self._need(rid)
        missing = [key for key, _ in QUESTIONS if key not in answers]
        if missing:
            raise RtwError("form incomplete", missing=",".join(missing))
        if not answers.get("sign"):
            raise RtwError("employee has not signed", rid=rid)
        rec.answers = dict(answers)
        rec.held_on = day
        rec.held_by = by
        rec.state = states.RTW_DONE
        self._sync(rec)
        return rec

    def waive(self, rid, by, reason):
        if not reason:
            raise RtwError("a reason is needed to waive", rid=rid)
        rec = self._need(rid)
        rec.state = states.RTW_WAIVED
        rec.waiver = "%s: %s" % (by, reason)
        self._sync(rec)
        return rec

    def refresh(self, today):
        """Move due or booked records past their due date to OVERDUE. Returns how many changed."""
        n = 0
        for rec in self.ledger.rtw:
            if rec.state in (states.RTW_DUE, states.RTW_BOOKED) and rec.due < today:
                rec.state = states.RTW_OVERDUE
                self._sync(rec)
                n += 1
        return n

    def _need(self, rid):
        rec = self._by_request(rid)
        if rec is None:
            raise RtwError("no interview record", rid=rid)
        return rec

    def outstanding(self, site=None):
        out = []
        for rec in self.ledger.rtw:
            if rec.state in (states.RTW_DONE, states.RTW_WAIVED):
                continue
            emp = self.ledger.employee(rec.employee)
            if site is not None and emp.site != site:
                continue
            out.append(rec)
        return sorted(out, key=lambda r: (r.due, r.employee))

    def completion_rate(self, site=None):
        """Per cent of records at the site that are DONE or WAIVED, one decimal; 100.0 when there are none."""
        total = done = 0
        for rec in self.ledger.rtw:
            emp = self.ledger.employee(rec.employee)
            if site is not None and emp.site != site:
                continue
            total += 1
            if rec.state in (states.RTW_DONE, states.RTW_WAIVED):
                done += 1
        if total == 0:
            return 100.0
        return round(done * 100.0 / total, 1)

    def late_interviews(self):
        """Records closed after their due day: (record, days late)."""
        out = []
        for rec in self.ledger.rtw:
            if rec.state == states.RTW_DONE and rec.held_on and rec.held_on > rec.due:
                out.append((rec, rec.held_on - rec.due))
        return out


def form_lines(rec, emp):
    """Text of the printed form."""
    lines = ["RETURN TO WORK INTERVIEW", "Employee: %s %s" % (emp.number, emp.name),
             "Returned:  %s" % day_text(rec.return_day), "Due by:    %s" % day_text(rec.due), ""]
    for key, text in QUESTIONS:
        ans = rec.answers.get(key)
        mark = "[x]" if ans else "[ ]"
        lines.append("%s %s" % (mark, text))
    return lines

# ============================================================================================
# Long-term sickness cases
# (was longterm.py; moved here when the package was tidied)
# ============================================================================================
# Long-term sickness cases.
#
# A case opens when a person has been off sick for ``CASE_TRIGGER`` consecutive working days (counting
# across requests that join up), or has had ``SPELL_TRIGGER`` spells in 26 weeks. It stays open until a
# phased return is finished or HR closes it.
#
# The case is a small state machine of its own with named steps; ``advance`` moves it on only through
# the allowed order so the paperwork cannot be skipped:
#
#     OPEN -> OH_REFERRED -> OH_REPORT_IN -> MEETING_HELD -> (PHASED_RETURN ->) CLOSED
#
# Phased return: ``PhasedReturn`` holds a list of (first day, hours per week percent) steps; ``hours_on``
# tells payroll how many contracted hours apply on a day during the return (the employee is paid for hours
# worked plus sick pay for the shortfall, which summaries.pay_period_effects does not do yet -- TODO).


CASE_TRIGGER = 20          # consecutive working days
SPELL_TRIGGER = 4          # spells in the last 26 weeks
SPELL_WINDOW = 26 * 7

OPEN = "OPEN"
OH_REFERRED = "OH_REFERRED"
OH_REPORT_IN = "OH_REPORT_IN"
MEETING_HELD = "MEETING_HELD"
PHASED_RETURN = "PHASED_RETURN"
CLOSED = "CLOSED"

_ORDER = (OPEN, OH_REFERRED, OH_REPORT_IN, MEETING_HELD, PHASED_RETURN, CLOSED)


class CaseError(AbsenceError):
    code = "ABS080"


class Case(object):
    def __init__(self, number, opened_on, reason):
        self.number = number
        self.opened_on = opened_on
        self.reason = reason            # 'LENGTH' or 'SPELLS'
        self.step = OPEN
        self.dates = {OPEN: opened_on}
        self.phased = None
        self.notes = []

    def __repr__(self):
        return "<Case %s %s %s>" % (self.number, self.reason, self.step)


def consecutive_working_days(ledger, number, on_day):
    """Working days of unbroken sickness ending at ``on_day`` (0 if not off sick that day)."""
    emp = ledger.employee(number)
    sick = [r for r in ledger.requests
            if r.employee == number and r.type_code == abs_types.SICK and r.state in states.OFF_STATES]
    if not sick:
        return 0

    def off(d):
        return any(r.covers(d) for r in sick)

    if not off(on_day):
        return 0
    count = 0
    d = on_day
    while d > on_day - 400:
        if emp.pattern.works_on(d):
            if not off(d):
                break
            count += 1
        d -= 1
    return count


def spells_recent(ledger, number, on_day):
    lo = on_day - SPELL_WINDOW
    n = 0
    for r in ledger.requests:
        if r.employee == number and r.type_code == abs_types.SICK and r.state in states.OFF_STATES:
            if r.last >= lo and r.first <= on_day:
                n += 1
    return n


def should_open(ledger, number, on_day):
    """'LENGTH', 'SPELLS' or None."""
    if consecutive_working_days(ledger, number, on_day) >= CASE_TRIGGER:
        return "LENGTH"
    if spells_recent(ledger, number, on_day) >= SPELL_TRIGGER:
        return "SPELLS"
    return None


class CaseFile(object):
    """All cases, kept on the ledger as ``ledger.cases`` (created on first use)."""

    def __init__(self, ledger):
        self.ledger = ledger
        if not hasattr(ledger, "cases"):
            ledger.cases = []

    def open_cases(self):
        return [c for c in self.ledger.cases if c.step != CLOSED]

    def for_employee(self, number):
        for c in self.ledger.cases:
            if c.number == number and c.step != CLOSED:
                return c
        return None

    def scan(self, on_day):
        """Open a case for anyone who has newly reached a trigger. Returns the new cases."""
        made = []
        for num in sorted(self.ledger.employees):
            if self.for_employee(num) is not None:
                continue
            why = should_open(self.ledger, num, on_day)
            if why:
                case = Case(num, on_day, why)
                self.ledger.cases.append(case)
                made.append(case)
        return made

    def advance(self, case, to_step, on_day, note=""):
        if to_step not in _ORDER:
            raise CaseError("unknown step", step=to_step)
        here = _ORDER.index(case.step)
        there = _ORDER.index(to_step)
        # PHASED_RETURN may be skipped; nothing else may
        if there <= here:
            raise CaseError("cannot go back", step=case.step, to=to_step)
        if there > here + 1 and not (case.step == MEETING_HELD and to_step == CLOSED):
            raise CaseError("steps cannot be skipped", step=case.step, to=to_step)
        case.step = to_step
        case.dates[to_step] = on_day
        if note:
            case.notes.append((on_day, note))
        return case

    def close_if_back(self, on_day):
        """Close cases whose phased return has run its course. Returns closed cases."""
        closed = []
        for c in self.open_cases():
            if c.step == PHASED_RETURN and c.phased is not None and on_day > c.phased.end_day():
                self.advance(c, CLOSED, on_day, "phased return finished")
                closed.append(c)
        return closed


class PhasedReturn(object):
    """Steps of (first day, percent of contracted hours), in date order."""

    def __init__(self, steps):
        if not steps:
            raise CaseError("a phased return needs at least one step")
        ordered = sorted(steps)
        for _, pct in ordered:
            if pct <= 0 or pct > 100:
                raise CaseError("percent out of range", percent=pct)
        self.steps = ordered
        self.length_days = 28      # each step after the last one runs this long unless the next starts

    def percent_on(self, day):
        pct = 0
        for first, value in self.steps:
            if day >= first:
                pct = value
            else:
                break
        if day > self.end_day():
            return 100
        return pct

    def end_day(self):
        return self.steps[-1][0] + self.length_days - 1

    def hours_on(self, pattern, day):
        """Contracted hours (hundredths) for the day, scaled by the step percent, to the quarter hour."""
        full = pattern.hours_on(day)
        scaled = full * self.percent_on(day) // 100
        return scaled - (scaled % 25)

    def lines(self):
        return ["from %s: %d%%" % (day_text(f), p) for f, p in self.steps]


def attach_phased_return(case, steps):
    case.phased = PhasedReturn(steps)
    return case.phased


def case_lines(ledger):
    cf = CaseFile(ledger)
    rows = []
    for c in sorted(cf.open_cases(), key=lambda c: (c.opened_on, c.number)):
        emp = ledger.employee(c.number)
        rows.append("%s %-16s %-7s %-13s since %s" % (c.number, emp.name, c.reason, c.step, day_text(c.opened_on)))
    return rows or ["no open cases"]
