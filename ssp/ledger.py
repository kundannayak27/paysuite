"""SSP claim state machine and payment ledger.

A claim moves through

    OPEN  -> ASSESSED -> PAYING -> ENDED
                      \\-> NOT_DUE
    PAYING -> EXHAUSTED   (28 weeks used)
    any    -> CANCELLED   (absence withdrawn by HR)

The ledger records what was posted for each pay week of each claim, so a re-run of the same week does
not double pay: post_case() posts only the difference from what is already there, and a difference
is a negative adjustment when HR has changed the dates.

A pay period is two pay weeks.  PERIOD_ANCHOR is the Monday that starts a known period; keep it in
step with the payroll calendar (it is the first Monday of the 2024 calendar and periods are counted
from there, forwards or back).
"""

from paysuite.core.dates import week_commencing
from paysuite.ssp import schemes
from paysuite.ssp.dayutil import make_day, fmt_day

PERIOD_ANCHOR = make_day(2024, 1, 1)

ST_OPEN = "OPEN"
ST_ASSESSED = "ASSESSED"
ST_PAYING = "PAYING"
ST_ENDED = "ENDED"
ST_NOT_DUE = "NOT_DUE"
ST_EXHAUSTED = "EXHAUSTED"
ST_CANCELLED = "CANCELLED"

TRANSITIONS = {
    ST_OPEN: (ST_ASSESSED, ST_CANCELLED),
    ST_ASSESSED: (ST_PAYING, ST_NOT_DUE, ST_CANCELLED),
    ST_PAYING: (ST_ENDED, ST_EXHAUSTED, ST_CANCELLED, ST_PAYING),
    ST_ENDED: (ST_CANCELLED,),
    ST_NOT_DUE: (ST_CANCELLED, ST_ASSESSED),
    ST_EXHAUSTED: (ST_CANCELLED,),
    ST_CANCELLED: (),
}


class LedgerError(Exception):
    pass


def period_start(day):
    """Monday starting the two-week pay period containing `day`."""
    monday = week_commencing(day)
    weeks = (monday - PERIOD_ANCHOR) // 7
    return PERIOD_ANCHOR + 14 * (weeks // 2)


def period_label(day):
    p = period_start(day)
    return "%s/%s" % (fmt_day(p), fmt_day(p + 13)[5:])


class Claim(object):
    def __init__(self, employee, first_day):
        self.employee = employee
        self.first_day = first_day
        self.state = ST_OPEN
        self.history = [(ST_OPEN, None)]

    def move(self, new_state, note=None):
        if new_state not in TRANSITIONS[self.state]:
            raise LedgerError("claim %s/%s cannot go %s -> %s" % (self.employee, fmt_day(self.first_day),
                                                                  self.state, new_state))
        self.state = new_state
        self.history.append((new_state, note))

    def terminal(self):
        return self.state in (ST_ENDED, ST_EXHAUSTED, ST_CANCELLED, ST_NOT_DUE)

    def __repr__(self):
        return "<Claim %s %s %s>" % (self.employee, fmt_day(self.first_day), self.state)


class Entry(object):
    __slots__ = ("employee", "claim_first", "week", "days", "ssp", "company", "serial")

    def __init__(self, employee, claim_first, week, days, ssp, company, serial):
        self.employee = employee
        self.claim_first = claim_first
        self.week = week
        self.days = days
        self.ssp = ssp
        self.company = company
        self.serial = serial

    def total(self):
        return self.ssp + self.company


class Ledger(object):
    def __init__(self):
        self.claims = {}
        self.entries = []
        self._posted = {}       # (employee, claim_first, week) -> [days, ssp, company] net so far
        self._serial = 0

    def claim(self, employee, first_day):
        key = (employee, first_day)
        if key not in self.claims:
            self.claims[key] = Claim(employee, first_day)
        return self.claims[key]

    def post(self, employee, claim_first, week, days, ssp, company):
        """Post a pay week.  Posts only the change from what is already posted; returns the Entry
        written or None when nothing changed."""
        key = (employee, claim_first, week)
        prev = self._posted.get(key, [0, 0, 0])
        d_days, d_ssp, d_co = days - prev[0], ssp - prev[1], company - prev[2]
        if d_days == 0 and d_ssp == 0 and d_co == 0:
            return None
        self._serial += 1
        e = Entry(employee, claim_first, week, d_days, d_ssp, d_co, self._serial)
        self.entries.append(e)
        self._posted[key] = [days, ssp, company]
        return e

    def totals_for_period(self, period_first):
        ssp = co = 0
        for e in self.entries:
            if period_start(e.week) == period_first:
                ssp += e.ssp
                co += e.company
        return ssp, co

    def by_employee(self, employee):
        return [e for e in self.entries if e.employee == employee]

    def posted_total(self, employee):
        t = 0
        for e in self.entries:
            if e.employee == employee:
                t += e.total()
        return t

    def periods(self):
        seen = set()
        for e in self.entries:
            seen.add(period_start(e.week))
        return sorted(seen)

    def open_claims(self):
        return [c for k, c in sorted(self.claims.items()) if not c.terminal()]


def post_case(ledger, case, upto_day=None):
    """Post a casework.Case into the ledger.  Only pay weeks starting on or before upto_day are
    posted (default: all).  Moves the claim along the state machine.  Returns the entries written."""
    claim = ledger.claim(case.employee, case.first_day)
    if claim.state == ST_OPEN:
        claim.move(ST_ASSESSED)
    if case.agency:
        return []
    ssp_by_week = dict([(m, (d, p)) for m, d, p in case.weekly()])
    co_by_week = {}
    for monday, pence in schemes.weekly_company_totals(case.company_days):
        co_by_week[monday] = pence
    weeks = sorted(set(list(ssp_by_week.keys()) + list(co_by_week.keys())))
    written = []
    for monday in weeks:
        if upto_day is not None and monday > upto_day:
            continue
        days, ssp = ssp_by_week.get(monday, (0, 0))
        e = ledger.post(case.employee, case.first_day, monday, days, ssp, co_by_week.get(monday, 0))
        if e is not None:
            written.append(e)
    if case.paid_days or case.company_pence:
        if claim.state == ST_ASSESSED:
            claim.move(ST_PAYING)
        if case.end_reason == "EXHAUSTED" and claim.state == ST_PAYING:
            claim.move(ST_EXHAUSTED)
        elif case.end_reason == "ENDED" and claim.state == ST_PAYING:
            claim.move(ST_ENDED)
    elif claim.state == ST_ASSESSED:
        claim.move(ST_NOT_DUE, case.end_reason)
    return written


def cancel(ledger, employee, first_day, note="withdrawn"):
    """HR withdrew the absence: reverse what was posted and cancel the claim."""
    claim = ledger.claims.get((employee, first_day))
    if claim is None:
        raise LedgerError("no claim for %s starting %s" % (employee, fmt_day(first_day)))
    reversals = []
    for key in sorted(ledger._posted):
        if key[0] == employee and key[1] == first_day:
            e = ledger.post(employee, first_day, key[2], 0, 0, 0)
            if e is not None:
                reversals.append(e)
    claim.move(ST_CANCELLED, note)
    return reversals
