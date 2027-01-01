"""Data checks run on the feeds before cases are assessed, and on cases before they are posted.

Each check is a small function taking what it needs and returning a list of Finding.  run_all() runs
the lot and sorts the findings (errors first).  A finding never stops a run: the clerk reads the list
and decides.

Check numbers (CHK-nn) are quoted in the clerk's procedure document; do not renumber, retire a
number by leaving its function in place and removing it from CHECKS.
"""

from paysuite.ssp import incapacity, fitnotes
from paysuite.ssp.dayutil import fmt_day, overlap, span
from paysuite.ssp.patterns import is_qualifying
from paysuite.ssp.rates import MIN_PIW_DAYS, MAX_WEEKS, is_agency

SEV_ERROR = 0
SEV_WARN = 1
SEV_INFO = 2

SEV_TEXT = {SEV_ERROR: "ERROR", SEV_WARN: "WARN", SEV_INFO: "info"}


class Finding(object):
    __slots__ = ("code", "severity", "employee", "message")

    def __init__(self, code, severity, employee, message):
        self.code = code
        self.severity = severity
        self.employee = employee
        self.message = message

    def sort_key(self):
        return (self.severity, self.code, self.employee or "", self.message)

    def __str__(self):
        return "%-6s %-5s %-8s %s" % (self.code, SEV_TEXT[self.severity], self.employee or "-", self.message)


# --- feed checks -----------------------------------------------------------------------------------

def chk01_overlapping_absences(absences):
    """Two sickness absences for one person whose dates overlap but which carry different reasons
    (HR keyed the same illness twice, once as SICK and once as INJ)."""
    out = []
    rows = [a for a in incapacity.sort_absences(absences) if a.is_sick()]
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            a, b = rows[i], rows[j]
            if b.employee != a.employee:
                break
            if b.first > (a.last if a.last is not None else b.first):
                break
            if a.reason != b.reason:
                out.append(Finding("CHK-01", SEV_WARN, a.employee,
                                   "%s and %s overlap with reasons %s/%s" % (a.claim_id, b.claim_id,
                                                                            a.reason, b.reason)))
    return out


def chk02_open_too_long(absences, as_of, days=210):
    out = []
    for a in absences:
        if a.last is None and as_of - a.first >= days:
            out.append(Finding("CHK-02", SEV_WARN, a.employee,
                               "%s open for %d days since %s" % (a.claim_id, as_of - a.first,
                                                                  fmt_day(a.first))))
    return out


def chk03_future_dates(absences, as_of):
    out = []
    for a in absences:
        if a.first > as_of + 1:
            out.append(Finding("CHK-03", SEV_ERROR, a.employee, "%s starts in the future (%s)" % (
                a.claim_id, fmt_day(a.first))))
    return out


def chk04_agency_without_note(absences):
    """Agency staff with sickness: payroll only reports it, so say so once."""
    seen = set()
    out = []
    for a in absences:
        if a.is_sick() and is_agency(a.employee) and a.employee not in seen:
            seen.add(a.employee)
            out.append(Finding("CHK-04", SEV_INFO, a.employee, "agency worker, not paid SSP by us"))
    return out


def chk05_grade_changes(absences):
    """Same person, different grades on the absence lines."""
    by = {}
    for a in absences:
        by.setdefault(a.employee, set()).add(a.grade)
    out = []
    for emp in sorted(by):
        if len(by[emp]) > 1:
            out.append(Finding("CHK-05", SEV_INFO, emp, "grades on absence lines: %s" % ",".join(sorted(by[emp]))))
    return out


def chk06_pattern_vs_absence(spells, pattern_source):
    """A PIW whose days include no qualifying day at all -- the pattern is probably wrong."""
    out = []
    for emp in sorted(spells):
        for sp in spells[emp]:
            if not sp.is_piw():
                continue
            pat = pattern_source.pattern_on(emp, sp.first)
            n = 0
            for d in sp.days():
                if is_qualifying(pat, d):
                    n += 1
            if n == 0:
                out.append(Finding("CHK-06", SEV_ERROR, emp, "no qualifying days in PIW from %s on %s" % (
                    fmt_day(sp.first), pat.describe())))
    return out


def chk07_hire_missing(absences, hires):
    out = []
    seen = set()
    for a in absences:
        if a.is_sick() and a.employee not in hires and not is_agency(a.employee) and a.employee not in seen:
            seen.add(a.employee)
            out.append(Finding("CHK-07", SEV_WARN, a.employee, "no hire date; company scheme will use 0 months"))
    return out


def chk08_leaver_before_absence(absences, hires):
    out = []
    for a in absences:
        row = hires.get(a.employee)
        if row and row[1] is not None and a.first > row[1]:
            out.append(Finding("CHK-08", SEV_ERROR, a.employee, "%s starts after leaving date %s" % (
                a.claim_id, fmt_day(row[1]))))
    return out


# --- case checks -----------------------------------------------------------------------------------

def chk20_paid_over_cap(cases):
    out = []
    for c in cases:
        if c.chain is not None and c.chain.used_units > MAX_WEEKS * 420:
            out.append(Finding("CHK-20", SEV_ERROR, c.employee, "used more than %d weeks of entitlement" % MAX_WEEKS))
    return out


def chk21_paid_before_piw(cases):
    out = []
    for c in cases:
        if c.kind == "SHORT" and c.ssp_pence:
            out.append(Finding("CHK-21", SEV_ERROR, c.employee, "SSP on a spell shorter than %d days" % MIN_PIW_DAYS))
    return out


def chk22_waiting_days_short(cases):
    """A PIW that paid but served fewer than the waiting days."""
    out = []
    for c in cases:
        if c.kind == "CHAIN" and c.paid_days and not c.agency and c.waiting_served < 3:
            if c.spells[0].reasons() and all([r in ("COV", "ISOL") for r in c.spells[0].reasons()]):
                continue
            out.append(Finding("CHK-22", SEV_ERROR, c.employee, "paid with only %d waiting day(s)" % c.waiting_served))
    return out


def chk23_company_over_normal(cases):
    out = []
    for c in cases:
        for cd in c.company_days:
            if cd.ssp + cd.company > max(cd.normal, cd.ssp):
                out.append(Finding("CHK-23", SEV_ERROR, c.employee, "company pay on %s takes the day over normal pay" % fmt_day(cd.day)))
                break
    return out


def chk24_fit_note_overlap(book, employees):
    out = []
    for emp in employees:
        for a, b in book.overlaps(emp):
            out.append(Finding("CHK-24", SEV_WARN, emp, "fit notes %s and %s overlap" % (a.ref, b.ref)))
    return out


def chk25_late_notes(book, employees):
    out = []
    for emp in employees:
        for n in fitnotes.late_notes(book, emp):
            out.append(Finding("CHK-25", SEV_INFO, emp, "fit note %s issued %d days after it starts" % (n.ref, n.retro_days())))
    return out


CHECKS = ["CHK-01", "CHK-02", "CHK-03", "CHK-04", "CHK-05", "CHK-06", "CHK-07", "CHK-08",
          "CHK-20", "CHK-21", "CHK-22", "CHK-23", "CHK-24", "CHK-25"]


def run_all(feeds, cases, spell_map, pattern_source, as_of, skip=()):
    """All findings for a run, sorted.  `skip` is a collection of CHK numbers to leave out."""
    found = []
    ab = feeds.absences
    plan = [
        ("CHK-01", lambda: chk01_overlapping_absences(ab)),
        ("CHK-02", lambda: chk02_open_too_long(ab, as_of)),
        ("CHK-03", lambda: chk03_future_dates(ab, as_of)),
        ("CHK-04", lambda: chk04_agency_without_note(ab)),
        ("CHK-05", lambda: chk05_grade_changes(ab)),
        ("CHK-06", lambda: chk06_pattern_vs_absence(spell_map, pattern_source)),
        ("CHK-07", lambda: chk07_hire_missing(ab, feeds.hires)),
        ("CHK-08", lambda: chk08_leaver_before_absence(ab, feeds.hires)),
        ("CHK-20", lambda: chk20_paid_over_cap(cases)),
        ("CHK-21", lambda: chk21_paid_before_piw(cases)),
        ("CHK-22", lambda: chk22_waiting_days_short(cases)),
        ("CHK-23", lambda: chk23_company_over_normal(cases)),
        ("CHK-24", lambda: chk24_fit_note_overlap(feeds.fitnotes, sorted(spell_map))),
        ("CHK-25", lambda: chk25_late_notes(feeds.fitnotes, sorted(spell_map))),
    ]
    for code, fn in plan:
        if code in skip:
            continue
        found.extend(fn())
    found.sort(key=lambda f: f.sort_key())
    return found


def finding_lines(findings):
    return [str(f) for f in findings]


def count_by_severity(findings):
    out = {SEV_ERROR: 0, SEV_WARN: 0, SEV_INFO: 0}
    for f in findings:
        out[f.severity] += 1
    return out


def has_errors(findings):
    return count_by_severity(findings)[SEV_ERROR] > 0


def gap_between(a_first, a_last, b_first, b_last):
    """Days between two ranges, 0 when they touch or overlap (helper kept for CHK-01 follow ups)."""
    if overlap(a_first, a_last, b_first, b_last):
        return 0
    if a_last < b_first:
        return b_first - a_last - 1
    return a_first - b_last - 1


def _span_text(first, last):
    return "%s (%d days)" % (fmt_day(first), span(first, last))
