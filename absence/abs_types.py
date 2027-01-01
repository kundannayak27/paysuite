"""Absence types.

Table driven: to add a type, add a row to ``_ROWS`` and (if it has pay rules of its own) a schedule
to ``_PAY_SCHEDULES``. The ``AbsenceType`` objects are built once at import time.

Column order in ``_ROWS``:
    code, name, paid, takes_entitlement, needs_approval, bradford, rtw, notice_days, max_run, evidence_after

``max_run`` is the longest unbroken run of calendar days one request may cover (0 = no limit).
``evidence_after`` is the number of calendar days after which paperwork must be supplied (0 = never).

History:
    2019-03  table form introduced, replaces the if/elif chain in legacy_api
    2020-08  JURY added (court letter has to be attached)
    2021-01  TOIL taken out of AL; it keeps its own balance, see entitlement.ToilBalance
    2022-06  COMP notice_days set to 0 -- nobody can give notice of a bereavement
"""

from paysuite.absence.states import UnknownAbsenceType

AL = "AL"
SICK = "SICK"
COMP = "COMP"
UNPD = "UNPD"
TOIL = "TOIL"
JURY = "JURY"

_ROWS = [
    # code  name                       paid   entl   appr   brad   rtw    notice run  evid
    (AL,   "Annual leave",             True,  True,  True,  False, False, 7,     21,  0),
    (SICK, "Sickness absence",         True,  False, False, True,  True,  0,     0,   7),
    (COMP, "Compassionate leave",      True,  False, True,  False, False, 0,     5,   0),
    (UNPD, "Unpaid leave",             False, False, True,  False, False, 14,    28,  0),
    (TOIL, "Time off in lieu",         True,  False, True,  False, False, 3,     5,   0),
    (JURY, "Jury service",             True,  False, False, False, False, 0,     0,   1),
]

# pay schedules: list of (first day of the spell this applies from, percent of basic pay).
# Day numbers count qualifying working days of the spell from 1.
_PAY_SCHEDULES = {
    AL: [(1, 100)],
    # three waiting days, then 80% up to day 20, then half pay. Agreed with the union 2019.
    SICK: [(1, 0), (4, 80), (21, 50)],
    COMP: [(1, 100), (4, 50)],
    UNPD: [(1, 0)],
    TOIL: [(1, 100)],
    # the court pays loss of earnings; we top up nothing, but the first two days are covered by us
    JURY: [(1, 100), (3, 0)],
}

# the pay-element code written to the payroll interface for each type
_ELEMENT_CODES = {
    AL: "HOL",
    SICK: "SIC",
    COMP: "CMP",
    UNPD: "UPL",
    TOIL: "TIL",
    JURY: "JUR",
}


class AbsenceType(object):
    """One row of the table, with its pay schedule attached."""

    def __init__(self, row):
        (self.code, self.name, self.paid, self.takes_entitlement, self.needs_approval, self.bradford,
         self.rtw, self.notice_days, self.max_run, self.evidence_after) = row
        self.schedule = list(_PAY_SCHEDULES.get(self.code, [(1, 100 if self.paid else 0)]))
        self.element = _ELEMENT_CODES.get(self.code, "ABS")

    def pay_percent(self, spell_day):
        """Percent of basic pay for the ``spell_day``-th qualifying day (1-based) of a spell."""
        pct = 0
        for first, value in self.schedule:
            if spell_day >= first:
                pct = value
            else:
                break
        return pct

    def auto_approved(self):
        return not self.needs_approval

    def requires_evidence(self, run_length):
        if self.evidence_after == 0:
            return False
        return run_length > self.evidence_after

    def __repr__(self):
        return "<AbsenceType %s>" % self.code


_TYPES = {}
for _row in _ROWS:
    _TYPES[_row[0]] = AbsenceType(_row)


def get_type(code):
    """The AbsenceType for ``code`` (any case); raises UnknownAbsenceType."""
    key = str(code).strip().upper()
    try:
        return _TYPES[key]
    except KeyError:
        raise UnknownAbsenceType("no such absence type", code=code)


def all_codes():
    return sorted(_TYPES)


def paid_codes():
    return sorted(c for c in _TYPES if _TYPES[c].paid)


def is_known(code):
    return str(code).strip().upper() in _TYPES


# Old HR system codes. The weekly feed still sends these, see hr_feed.
FEED_ALIASES = {
    "HOLIDAY": AL,
    "HOL": AL,
    "A/L": AL,
    "SIC": SICK,
    "SICKNESS": SICK,
    "ILL": SICK,
    "BEREAVE": COMP,
    "BEREAVEMENT": COMP,
    "CMP": COMP,
    "NOPAY": UNPD,
    "UPL": UNPD,
    "LIEU": TOIL,
    "TIL": TOIL,
    "JURYDUTY": JURY,
    "JUR": JURY,
}


def from_feed_code(raw):
    """Map whatever the HR feed calls a type onto ours, or None when it is not one we know."""
    key = str(raw).strip().upper()
    if key in _TYPES:
        return key
    return FEED_ALIASES.get(key)


def describe_all():
    """Lines for the help page: one line per type."""
    lines = []
    for code in all_codes():
        t = _TYPES[code]
        flags = []
        if t.paid:
            flags.append("paid")
        if t.takes_entitlement:
            flags.append("uses entitlement")
        if t.bradford:
            flags.append("bradford")
        if t.rtw:
            flags.append("rtw")
        if not t.needs_approval:
            flags.append("no approval")
        lines.append("%-5s %-22s %s" % (t.code, t.name, ", ".join(flags)))
    return lines


def spell_pay_percentages(code, days):
    """Percent for each of ``days`` qualifying days of one spell, as a list."""
    t = get_type(code)
    return [t.pay_percent(n) for n in range(1, days + 1)]


def blended_percent(code, days):
    """Average percent over a whole spell, to one decimal. Used only in the manager summary."""
    if days <= 0:
        return 0.0
    pcts = spell_pay_percentages(code, days)
    return round(sum(pcts) / float(days), 1)
