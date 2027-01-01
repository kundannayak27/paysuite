"""Reconcile what the terminals show against the rota.

Two questions the shift managers ask every Monday: who was meant to be in and was not, and who turned up
without being on the rota. Plus the hours per site per day, which finance wants for the labour report.
"""

from paysuite.core.dates import day_text, parse_stamp, weekday
from paysuite.timeclock.pairing import DAY_NAMES


TOLERANCE = 30      # minutes either way before a worked shift counts as different from the rota


class Variance(object):
    __slots__ = ("employee", "day", "kind", "scheduled", "worked")

    def __init__(self, employee, day, kind, scheduled=None, worked=None):
        self.employee = employee
        self.day = day
        self.kind = kind            # ABSENT, UNSCHEDULED, SHORT, LONG
        self.scheduled = scheduled
        self.worked = worked

    def text(self):
        if self.kind == "ABSENT":
            return "%s %s %s: scheduled %s, nothing clocked" % (self.employee, day_text(self.day),
                                                                DAY_NAMES[weekday(self.day)],
                                                                _hours(self.scheduled))
        if self.kind == "UNSCHEDULED":
            return "%s %s: clocked %s, not on the rota" % (self.employee, day_text(self.day), _hours(self.worked))
        return "%s %s: scheduled %s, clocked %s (%s)" % (self.employee, day_text(self.day),
                                                         _hours(self.scheduled), _hours(self.worked),
                                                         self.kind.lower())


def _hours(mins):
    if mins is None:
        return "-"
    return "%d:%02d" % (mins // 60, mins % 60)


def worked_by_day(lines):
    """{(employee, day): minutes worked, breaks taken off}"""
    out = {}
    for ln in lines:
        a, b = parse_stamp(ln.clock_in), parse_stamp(ln.clock_out)
        if a is None or b is None:
            continue
        key = (ln.employee, a // 1440)
        out[key] = out.get(key, 0) + (b - a) - ln.break_min
    return out


def scheduled_minutes(schedule, employee, day):
    entry = schedule.lookup(employee, day)
    if entry is None:
        return None
    start, end = entry
    span = end - start
    if span <= 0:
        span += 1440
    return span


def compare(lines, schedule, first_day, last_day, employees=None):
    """Variances over an inclusive day range, for the employees on the rota (or the given list)."""
    worked = worked_by_day(lines)
    people = sorted(employees if employees is not None else schedule.table)
    out = []
    for emp in people:
        for day in range(first_day, last_day + 1):
            want = scheduled_minutes(schedule, emp, day)
            got = worked.get((emp, day))
            if want is None and got is None:
                continue
            if want is None:
                out.append(Variance(emp, day, "UNSCHEDULED", None, got))
            elif got is None:
                out.append(Variance(emp, day, "ABSENT", want, None))
            else:
                # the rota is gross of the break, the lines are net, so allow for a standard half hour
                diff = got - (want - (30 if want > 360 else 0))
                if diff < -TOLERANCE:
                    out.append(Variance(emp, day, "SHORT", want, got))
                elif diff > TOLERANCE:
                    out.append(Variance(emp, day, "LONG", want, got))
    return out


def unscheduled_people(lines, schedule):
    """Employees with export lines who are not on the rota at all."""
    return sorted(set(ln.employee for ln in lines) - set(schedule.table))


def hours_by_site_day(lines):
    """{(site, day): minutes}"""
    out = {}
    for ln in lines:
        a, b = parse_stamp(ln.clock_in), parse_stamp(ln.clock_out)
        if a is None or b is None:
            continue
        key = (ln.site, a // 1440)
        out[key] = out.get(key, 0) + (b - a) - ln.break_min
    return out


def headcount(lines, site, stamp):
    """Number of people clocked in at a site at an instant."""
    n = 0
    for ln in lines:
        if ln.site != site:
            continue
        a, b = parse_stamp(ln.clock_in), parse_stamp(ln.clock_out)
        if a is not None and b is not None and a <= stamp < b:
            n += 1
    return n


def site_report(lines):
    rows = hours_by_site_day(lines)
    out = []
    for (site, day) in sorted(rows):
        out.append("%-5s %s %7s" % (site, day_text(day), _hours(rows[(site, day)])))
    return out


# Named shift patterns and (deprecated) punch rounding.
# Patterns are for the exception report and the rota tool: "this was a Late" reads better than a pair of
# times. Rounding is here because issue 2 of the standard rounded clock times to the quarter hour. Issue 3
# pays from the actual minute, so ``NONE`` is the rule in force; the others are kept so that old periods can
# be re-run (``compat`` asks for them by name).


PATTERNS = [
    # name, nominal start (minute of day), nominal length (minutes), how far either way still counts
    ("EARLY", 6 * 60, 8 * 60, 45),
    ("DAY", 8 * 60, 8 * 60, 45),
    ("LATE", 14 * 60, 8 * 60, 45),
    ("NIGHT", 22 * 60, 8 * 60, 45),
    ("LONGDAY", 7 * 60, 12 * 60, 60),
    ("LONGNIGHT", 19 * 60, 12 * 60, 60),
]

ROUND_NONE = "NONE"
ROUND_QUARTER = "QUARTER"
ROUND_FIVE = "FIVE"
ROUND_GRACE = "GRACE"

GRACE_MINUTES = 5

ROUNDING_RULES = (ROUND_NONE, ROUND_QUARTER, ROUND_FIVE, ROUND_GRACE)


def classify(start_stamp, elapsed):
    """Pattern name for a shift or None. Matches on start time first, length second."""
    mod = start_stamp % 1440
    best = None
    best_gap = None
    for name, nominal, length, slack in PATTERNS:
        gap = min((mod - nominal) % 1440, (nominal - mod) % 1440)
        if gap > slack:
            continue
        if abs(elapsed - length) > 90:
            continue
        if best_gap is None or gap < best_gap:
            best, best_gap = name, gap
    return best


def classify_pair(pair):
    if not pair.complete:
        return None
    return classify(pair.in_stamp, pair.elapsed())


def count_patterns(pairs):
    out = {}
    for pr in pairs:
        name = classify_pair(pr) or "OTHER"
        out[name] = out.get(name, 0) + 1
    return out


def round_stamp(stamp, rule, nominal=None, is_start=True):
    """Apply a rounding rule to a stamp.

    QUARTER goes to the nearest quarter hour, halves up. FIVE the same on five minutes. GRACE only snaps to
    ``nominal`` when the punch is within five minutes of it; ``nominal`` is required for it.
    """
    if rule == ROUND_NONE:
        return stamp
    if rule == ROUND_QUARTER:
        return _nearest(stamp, 15)
    if rule == ROUND_FIVE:
        return _nearest(stamp, 5)
    if rule == ROUND_GRACE:
        if nominal is None:
            return stamp
        if abs(stamp - nominal) <= GRACE_MINUTES:
            return nominal
        return stamp
    raise ValueError("unknown rounding rule %r" % (rule,))


def _nearest(stamp, unit):
    return ((2 * stamp + unit) // (2 * unit)) * unit


def round_pair(pair, rule):
    """Round the ends of a pair in place (through the override fields). Returns the pair."""
    if rule == ROUND_NONE or not pair.complete:
        return pair
    a = round_stamp(pair.in_stamp, rule)
    b = round_stamp(pair.out_stamp, rule)
    if b > a:
        pair.in_stamp_override = a
        pair.out_stamp_override = b
    return pair


def usual_pattern_for(history):
    """Most common pattern name in a list of names, ties broken alphabetically. None for empty input."""
    counts = {}
    for name in history:
        if name:
            counts[name] = counts.get(name, 0) + 1
    if not counts:
        return None
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def is_weekend_start(stamp):
    return weekday(stamp // 1440) >= 5


def overnight(pair):
    if not pair.complete:
        return False
    return pair.out_stamp // 1440 != pair.in_stamp // 1440
