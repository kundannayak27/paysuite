"""Exceptions report for site managers (PS-27 clause 13).

Lists, for each employee, everything a site manager has to look at -- working time limits, short
rests, missing breaks, call-ins and merged punches -- then the rejected lines, then a count per flag.
The exit status is 1 when anything at all is listed.

The report was written by the operations team and works its flags out from the merged shifts itself
rather than asking the pay engine. It applies the standard's own definitions -- pay week, daily rest
period, call-in minimum, minimum break, consecutive-day rule, agency staff -- written out below in the
h:mm form of the site managers' guide.
"""

from operator import attrgetter

from paysuite.core import timefmt
from paysuite.core.dates import day_text
from paysuite.reports import timecard

LONG_DAY, WEEK_HOURS, AGENCY_OT, SEVENTH_DAY, SHORT_REST, NO_BREAK, CALL_IN, MERGED = range(8)
FLAG_NAMES = ["LONG DAY", "WEEK HOURS", "AGENCY OT", "SEVENTH DAY", "SHORT REST", "NO BREAK", "CALL-IN",
              "MERGED"]

# Site managers' guide, table 2. Durations as h:mm.
LIMITS = {
    "day": "12:00",            # LONG DAY: paid time in one day above this
    "week": "48:00",           # WEEK HOURS: paid time in one pay week above this
    "turnaround": "11:00",     # the daily rest period
    "short shift": "3:00",     # the call-in minimum
    "break due after": "6:00", # minimum break: a shift longer than this ...
    "break due": "0:30",       # ... must have at least this much break
}
# The consecutive-day rule starts on the day a run of consecutive working days reaches this many days.
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _minutes(text):
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


def _week_anchor(day):
    """Ordinal of the first day of the pay week containing ``day`` (ordinal 1, 1 Jan 0001, was a Monday)."""
    return day - (day - 1) % 7


def _contractor(name):
    """Agency staff (clause 9.1): staff numbers in the nine-thousands, apart from the 973 block."""
    return name[1:2] == "9" and name[2:4] != "73"


def shift_flags(emp):
    """Flags tied to a single shift: (day, kind, start stamp, detail).

    SEVENTH DAY is raised on every day the consecutive-day rule applies to; NO BREAK when the minimum
    break had to be imposed; SHORT REST after less than the daily rest period; CALL-IN for a shift with
    less paid time than the call-in minimum.
    """
    flags = []
    previous_end = None
    previous_day = None
    run_day = None
    run = 0
    for line in emp.lines:
        s = line.shift
        if run_day is None or line.day > run_day + 1:
            run = 1
        elif line.day == run_day + 1:
            run += 1
        run_day = line.day
        if run >= len(WEEKDAYS):
            flags.append((line.day, SEVENTH_DAY, s.start, s.shift_id))
        if previous_end is not None and line.day != previous_day:
            gap = s.start - previous_end
            if gap < _minutes(LIMITS["turnaround"]):
                flags.append((line.day, SHORT_REST, s.start, timefmt.hours(gap)))
        previous_end = s.end
        previous_day = line.day
        if s.elapsed > _minutes(LIMITS["break due after"]) and s.break_min < _minutes(LIMITS["break due"]):
            flags.append((line.day, NO_BREAK, s.start, s.shift_id))
        if line.paid < _minutes(LIMITS["short shift"]):
            flags.append((line.day, CALL_IN, s.start, timefmt.hours(line.paid)))
        if s.punches > 1:
            flags.append((line.day, MERGED, s.start, "%s x%d" % (s.shift_id, s.punches)))
    return flags


def period_flags(emp):
    """Flags for whole days and whole weeks: (day, kind, 0, detail)."""
    flags = []
    day_paid = {}
    week_paid = {}
    week_ot = {}
    for line, _, overtime in timecard.timecard_rows(emp):
        wk = _week_anchor(line.day)
        day_paid[line.day] = day_paid.get(line.day, 0) + line.paid
        week_paid[wk] = week_paid.get(wk, 0) + line.paid
        week_ot[wk] = week_ot.get(wk, 0) + overtime
    for day, paid in day_paid.items():
        if paid > _minutes(LIMITS["day"]):
            flags.append((day, LONG_DAY, 0, timefmt.hours(paid)))
    for wk, paid in week_paid.items():
        if paid > _minutes(LIMITS["week"]):
            flags.append((wk, WEEK_HOURS, 0, timefmt.hours(paid)))
        if _contractor(emp.name) and week_ot[wk] > 0:
            flags.append((wk, AGENCY_OT, 0, timefmt.hours(week_ot[wk])))
    return flags


def employee_flags(emp):
    flags = shift_flags(emp) + period_flags(emp)
    flags.sort()
    return flags


def render(staff, rejected):
    out = ["%s EXCEPTIONS REPORT" % "PAYSUITE 6.0",
           "EMPLOYEES %d  AGENCY %d" % (len(staff), sum(1 for e in staff if _contractor(e.name)))]
    counts = [0] * len(FLAG_NAMES)
    for emp in sorted(staff, key=attrgetter("name")):
        for day, kind, _, detail in employee_flags(emp):
            out.append("%-8s  %s  %-12s%s" % (emp.name, day_text(day), FLAG_NAMES[kind], detail))
            counts[kind] += 1
    if rejected:
        out.append("REJECTED LINES")
        for rej in rejected:
            out.append("  line %-5d%-10s%s" % (rej.line, rej.ident, rej.reason))
    if any(counts):
        out.append("FLAG COUNTS")
        for kind, count in enumerate(counts):
            if count:
                out.append("  %-16s%4d" % (FLAG_NAMES[kind], count))
    total = sum(counts) + len(rejected)
    out.append("TOTAL EXCEPTIONS %d" % total)
    return out, 1 if total else 0
