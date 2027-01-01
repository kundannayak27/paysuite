"""Nightly and period-end jobs for absence.

``nightly`` is what the 02:00 job runs. It does the same few things in the same order every time:

  1. sweep the workflow (approved leave in the past -> TAKEN, undecided past start -> LAPSED)
  2. open RTW interviews for sickness that has ended, then refresh overdue ones
  3. work out who has crossed a Bradford level since yesterday
  4. collect evidence still missing
  5. prepare the outbox of letters

Each step is a small function returning a list; ``Nightly`` just keeps them together and times
nothing. Steps never raise -- a failure in one is recorded and the next still runs.
"""

from paysuite.absence import (abs_types, bank_holidays, bradford, entitlement, evidence, notices, rtw, states,
                              summaries, workflow)
from paysuite.absence.states import AbsenceError
from paysuite.absence.requests import RequestBook
from paysuite.absence.notices import days_text, hours_text
from paysuite.core.dates import day_text


class Nightly(object):
    def __init__(self, ledger, today):
        self.ledger = ledger
        self.today = today
        self.log = []
        self.problems = []
        self.taken = 0
        self.lapsed = 0
        self.new_rtw = []
        self.overdue = 0
        self.crossed = []
        self.missing_evidence = []
        self.letters = []

    def _step(self, name, fn):
        try:
            fn()
            self.log.append("%s: ok" % name)
        except (AbsenceError, ValueError, KeyError) as exc:
            self.problems.append((name, str(exc)))
            self.log.append("%s: FAILED" % name)

    def run(self):
        self._step("sweep", self._sweep)
        self._step("rtw", self._rtw)
        self._step("bradford", self._bradford)
        self._step("evidence", self._evidence)
        self._step("letters", self._letters)
        return self

    # -- steps -------------------------------------------------------------------------------------
    def _sweep(self):
        flow = workflow.Workflow(self.ledger, RequestBook(self.ledger), self.today)
        self.taken, self.lapsed = flow.sweep(self.today)

    def _rtw(self):
        desk = rtw.RtwDesk(self.ledger)
        self.new_rtw = desk.sweep_new(self.today)
        self.overdue = desk.refresh(self.today)

    def _bradford(self):
        before = dict((n, bradford.level_code(bradford.score(self.ledger, n, self.today - 1)))
                      for n in self.ledger.employees)
        for num in sorted(self.ledger.employees):
            now = bradford.level_code(bradford.score(self.ledger, num, self.today))
            if now != before[num] and now != "NONE":
                self.crossed.append((num, before[num], now))

    def _evidence(self):
        self.missing_evidence = evidence.missing_report(self.ledger, self.today)

    def _letters(self):
        recent = [r for r in self.ledger.requests if r.history and r.history[-1][0] == r.state]
        self.letters = notices.outbox(self.ledger, [r for r in recent if r.state in (states.APPROVED, states.REJECTED, states.QUERIED)])

    def report_lines(self):
        out = ["Absence nightly job"]
        out.extend("  " + line for line in self.log)
        out.append("  taken %d, lapsed %d" % (self.taken, self.lapsed))
        out.append("  new RTW records %d, overdue %d" % (len(self.new_rtw), self.overdue))
        for num, old, new in self.crossed:
            out.append("  Bradford %s: %s -> %s" % (num, old, new))
        for rid, num, what in self.missing_evidence:
            out.append("  missing %s %s: %s" % (num, rid, what))
        for name, why in self.problems:
            out.append("  PROBLEM in %s: %s" % (name, why))
        return out


def nightly(ledger, today):
    return Nightly(ledger, today).run()


def period_close_checks(ledger, period_start):
    """Things that should be settled before the pay run takes the absence file.

    Returns a list of (severity, text); severity is 'STOP' or 'NOTE'. STOP items would give wrong pay:
    pending requests that overlap the period (they might be approved afterwards), and sickness with no
    sign of an RTW record.
    """
    last = period_start + summaries.PERIOD_DAYS - 1
    out = []
    for r in ledger.requests:
        if r.last < period_start or r.first > last:
            continue
        if r.state in (states.SUBMITTED, states.QUERIED):
            out.append(("STOP", "%s %s still %s" % (r.rid, r.employee, states.state_name(r.state))))
        if r.state == states.CANCEL_REQ:
            out.append(("STOP", "%s %s cancellation not decided" % (r.rid, r.employee)))
    for rec in ledger.rtw:
        if rec.state == states.RTW_OVERDUE and rec.return_day <= last:
            out.append(("NOTE", "RTW for %s overdue since day %d" % (rec.employee, rec.due)))
    return sorted(out)


def can_close(ledger, period_start):
    return not any(sev == "STOP" for sev, _ in period_close_checks(ledger, period_start))


def weeks_until_period_end(day):
    first, last = summaries.pay_period_for(day)
    return (last - day) // 7

# ============================================================================================
# Consistency checks
# (was checks.py; moved here when the package was tidied)
# ============================================================================================
# Consistency checks over a Ledger.
#
# Run by HR before a period close and by support when someone says "the numbers are wrong". Each check is
# a function ``check_xxx(ledger)`` returning a list of ``Finding``; ``run_all`` calls every function in
# ``CHECKS`` in order. Checks only read.
#
# Severity: 1 = inconsistent data (pay could be wrong), 2 = odd but harmless, 3 = information.


class Finding(object):
    def __init__(self, severity, check, subject, text):
        self.severity = severity
        self.check = check
        self.subject = subject
        self.text = text

    def __lt__(self, other):
        return (self.severity, self.check, self.subject) < (other.severity, other.check, other.subject)

    def line(self):
        return "[%d] %-10s %-8s %s" % (self.severity, self.check, self.subject, self.text)

    def __repr__(self):
        return "Finding(%d %s %s)" % (self.severity, self.check, self.subject)


def check_overlaps(ledger):
    out = []
    by_emp = {}
    for r in ledger.requests:
        if r.state in (states.REJECTED, states.CANCELLED, states.LAPSED):
            continue
        by_emp.setdefault(r.employee, []).append(r)
    for number, reqs in sorted(by_emp.items()):
        reqs.sort(key=lambda r: (r.first, r.last))
        for i, a in enumerate(reqs):
            for b in reqs[i + 1:]:
                if b.first > a.last:
                    break
                if a.last == b.first and a.part_last == states.AM_ONLY and b.part_first == states.PM_ONLY:
                    continue
                out.append(Finding(1, "overlap", number, "%s and %s overlap on %s" % (a.rid, b.rid, day_text(b.first))))
    return out


def check_hours(ledger):
    """Stored hours should equal a fresh calculation. They differ if a pattern changed after booking."""
    out = []
    for r in ledger.requests:
        emp = ledger.employee(r.employee)
        if emp is None:
            out.append(Finding(1, "hours", r.rid, "unknown employee " + r.employee))
            continue
        old = r.hours
        old_days = r.working_days
        region = bank_holidays.region_for_site(emp.site)
        now = r.recalc(emp.pattern, region)
        if now != old:
            out.append(Finding(2, "hours", r.rid, "stored %s, now %s" % (hours_text(old), hours_text(now))))
        # recalc overwrote the request; put it back as it was so a check never changes anything
        r.hours = old
        r.working_days = old_days
    return out


def check_balances(ledger, year):
    out = []
    for number in sorted(ledger.employees):
        bal = entitlement.balance(ledger, number, year)
        if bal["left"] < -800:
            out.append(Finding(1, "balance", number, "overdrawn by %s hours" % hours_text(-bal["left"])))
        elif bal["left"] < 0:
            out.append(Finding(2, "balance", number, "overdrawn by %s hours" % hours_text(-bal["left"])))
        elif bal["total"] and bal["left"] * 2 > bal["total"] + 0 and bal["months"] == 12:
            out.append(Finding(3, "balance", number, "more than half the year's leave unused (%s h)" % hours_text(bal["left"])))
    return out


def check_toil(ledger):
    out = []
    totals = {}
    for t in ledger.toil:
        totals[t.employee] = totals.get(t.employee, 0) + t.hours
    for number, total in sorted(totals.items()):
        if total < 0:
            out.append(Finding(1, "toil", number, "negative TOIL balance %s" % hours_text(total)))
        elif total > entitlement.MAX_TOIL_BALANCE:
            out.append(Finding(2, "toil", number, "TOIL above cap: %s" % hours_text(total)))
    return out


def check_states(ledger):
    out = []
    for r in ledger.requests:
        if r.state not in states.ALL_STATES:
            out.append(Finding(1, "state", r.rid, "unknown state %r" % (r.state,)))
        if r.state == states.APPROVED and not r.decided_by and r.source != states.SRC_HRFEED:
            out.append(Finding(2, "state", r.rid, "approved with nobody recorded"))
        if r.state in (states.SUBMITTED, states.QUERIED) and r.type.auto_approved():
            out.append(Finding(2, "state", r.rid, "%s should not wait for approval" % r.type_code))
        if r.state == states.REJECTED and r.history and not r.history[-1][3]:
            out.append(Finding(3, "state", r.rid, "rejected without a reason"))
    return out


def check_rtw(ledger):
    out = []
    have = set(rec.rid for rec in ledger.rtw)
    for r in ledger.requests:
        if r.type_code == abs_types.SICK and r.state in (states.TAKEN,) and r.rid not in have:
            out.append(Finding(2, "rtw", r.rid, "sickness taken with no return-to-work record"))
    for rec in ledger.rtw:
        if rec.state == states.RTW_DONE and rec.held_on is None:
            out.append(Finding(1, "rtw", rec.rid, "marked done with no date"))
    return out


def check_patterns(ledger):
    out = []
    for e in ledger.employees.values():
        if e.pattern.weekly_hours() == 0:
            out.append(Finding(1, "pattern", e.number, "pattern has no working days"))
        elif e.pattern.weekly_hours() > 4800:
            out.append(Finding(2, "pattern", e.number, "contracted over 48 hours a week"))
        if e.leave is not None and e.start is not None and e.leave < e.start:
            out.append(Finding(1, "pattern", e.number, "leaves before they start"))
    return out


def check_after_leaving(ledger):
    """Leave booked after the last day of employment."""
    out = []
    for r in ledger.requests:
        emp = ledger.employee(r.employee)
        if emp and emp.leave and r.last > emp.leave and r.state in states.HOLDING:
            out.append(Finding(1, "leaver", r.rid, "runs past leaving date %s" % day_text(emp.leave)))
    return out


CHECKS = [
    ("overlaps", check_overlaps),
    ("hours", check_hours),
    ("toil", check_toil),
    ("states", check_states),
    ("rtw", check_rtw),
    ("patterns", check_patterns),
    ("leavers", check_after_leaving),
]


def run_all(ledger, year=None):
    """Every check; the balance check is added when ``year`` is given. Sorted worst first."""
    found = []
    for _, fn in CHECKS:
        found.extend(fn(ledger))
    if year is not None:
        found.extend(check_balances(ledger, year))
    found.sort()
    return found


def report_lines(findings):
    if not findings:
        return ["absence data: no findings"]
    counts = {}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    head = "absence data: " + ", ".join("%d x severity %d" % (counts[s], s) for s in sorted(counts))
    return [head] + [f.line() for f in findings]


def totals_by_type(ledger):
    """Count and days per type over everything in the ledger -- the figure support quotes by phone."""
    out = {}
    for r in ledger.requests:
        n, d = out.get(r.type_code, (0, 0))
        out[r.type_code] = (n + 1, d + r.working_days)
    return dict((k, (n, days_text(d))) for k, (n, d) in out.items())
