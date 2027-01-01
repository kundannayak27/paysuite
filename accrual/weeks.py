"""Pay-week buckets.

The holiday pay reference period is counted in pay weeks (Monday to Sunday), so everything the
accrual code needs from the pay engine is first reduced to one ``WeekRecord`` per week: minutes paid,
pence earned in the elements that count as normal pay, minutes worked on public holidays.
"""

from paysuite.accrual import constants as K
from paysuite.accrual import util
from paysuite.core import dates

SRC_LIVE = "live"
SRC_HISTORY = "hist"
SRC_FILL = "fill"


class WeekRecord(object):
    __slots__ = ("wc", "minutes", "pence", "holiday_minutes", "days", "source")

    def __init__(self, wc, source=SRC_LIVE):
        self.wc = wc
        self.minutes = 0
        self.pence = 0
        self.holiday_minutes = 0
        self.days = set()
        self.source = source

    def add(self, day, minutes, pence, holiday=False):
        self.minutes += minutes
        self.pence += pence
        if holiday:
            self.holiday_minutes += minutes
        if minutes > 0:
            self.days.add(day)

    @property
    def paid(self):
        """A week counts as a paid week when anything was earned in it."""
        return self.pence > 0

    def copy(self):
        twin = WeekRecord(self.wc, self.source)
        twin.minutes = self.minutes
        twin.pence = self.pence
        twin.holiday_minutes = self.holiday_minutes
        twin.days = set(self.days)
        return twin

    def __repr__(self):
        return "WeekRecord(%s %d min %d p)" % (dates.day_text(self.wc), self.minutes, self.pence)


def line_pence(line, elements=K.REFERENCE_ELEMENTS):
    """Pence on a PayLine in the named elements."""
    return sum(getattr(line, name, 0) for name in elements)


def line_day(line):
    """Day ordinal of the clock-in date, whether or not ``line.day`` was filled in."""
    if getattr(line, "day", 0):
        return line.day
    return util.day_from_text(line.shift.start_day_text)


def lines_by_week(lines, elements=K.REFERENCE_ELEMENTS):
    """Dict of week-commencing day -> WeekRecord for the pay lines given."""
    out = {}
    for line in lines:
        day = line_day(line)
        wc = dates.week_commencing(day)
        rec = out.get(wc)
        if rec is None:
            rec = out[wc] = WeekRecord(wc)
        rec.add(day, line.paid, line_pence(line, elements), holiday=bool(line.holiday))
    return out


def minutes_by_day(lines):
    """Dict of day ordinal -> paid minutes."""
    out = {}
    for line in lines:
        day = line_day(line)
        out[day] = out.get(day, 0) + line.paid
    return out


def merge(left, right):
    """Combine two WeekRecords for the same week (live pay plus a late correction from history)."""
    if left.wc != right.wc:
        raise ValueError("different weeks")
    both = left.copy()
    both.minutes += right.minutes
    both.pence += right.pence
    both.holiday_minutes += right.holiday_minutes
    both.days |= right.days
    if right.source != left.source:
        both.source = SRC_HISTORY
    return both


def merge_maps(*maps):
    out = {}
    for one in maps:
        for wc, rec in one.items():
            out[wc] = merge(out[wc], rec) if wc in out else rec.copy()
    return out


def ordered(records):
    """Records, oldest first. Accepts a dict (by week) or any iterable of WeekRecord."""
    if isinstance(records, dict):
        records = records.values()
    return sorted(records, key=lambda r: r.wc)


def walk_back(from_wc, count):
    """Mondays going back from ``from_wc`` (inclusive), ``count`` of them."""
    wc = from_wc
    for _ in range(count):
        yield wc
        wc -= 7


def fill_gaps(records, first_wc, last_wc):
    """One record per week from first_wc to last_wc; weeks with no record come back empty (SRC_FILL)."""
    index = dict((r.wc, r) for r in ordered(records))
    wc = first_wc
    while wc <= last_wc:
        yield index.get(wc) or WeekRecord(wc, SRC_FILL)
        wc += 7


def in_range(records, first_wc, last_wc):
    for rec in ordered(records):
        if first_wc <= rec.wc <= last_wc:
            yield rec


def paid_weeks(records):
    for rec in ordered(records):
        if rec.paid:
            yield rec


def total_minutes(records):
    return sum(r.minutes for r in records)


def total_pence(records):
    return sum(r.pence for r in records)


def zero_runs(records, first_wc, last_wc):
    """Lengths (in weeks) of each run of unpaid weeks between the two Mondays, as (start_wc, length)."""
    run_start = None
    run = 0
    for rec in fill_gaps(records, first_wc, last_wc):
        if not rec.paid:
            if run_start is None:
                run_start = rec.wc
            run += 1
        elif run:
            yield run_start, run
            run_start, run = None, 0
    if run:
        yield run_start, run


def week_label(wc):
    return "w/c %s" % dates.day_text(wc)


def from_rows(rows, source=SRC_HISTORY):
    """WeekRecords from (wc, minutes, pence, holiday_minutes) tuples as the history reader gives them."""
    out = {}
    for wc, minutes, pence, hol in rows:
        wc = dates.week_commencing(wc)
        rec = out.get(wc)
        if rec is None:
            rec = out[wc] = WeekRecord(wc, source)
        rec.minutes += minutes
        rec.pence += pence
        rec.holiday_minutes += hol
        if minutes > 0:
            rec.days.add(wc)       # history only knows the week, so the Monday stands in for the days
    return out


class WeekIndex(object):
    """Read-only view of week records with zero as the default."""

    def __init__(self, records):
        self._map = dict((r.wc, r) for r in ordered(records))

    def get(self, wc):
        return self._map.get(wc) or WeekRecord(wc, SRC_FILL)

    def earliest(self):
        return min(self._map) if self._map else None

    def latest(self):
        return max(self._map) if self._map else None

    def __len__(self):
        return len(self._map)

    def __iter__(self):
        return iter(ordered(self._map))


def staff_weeks(staff_pay):
    """{staff number: {wc: WeekRecord}} from a list of EmployeePay."""
    return dict((emp.name, lines_by_week(emp.lines)) for emp in staff_pay)


def days_worked(records):
    """Distinct days worked over the records."""
    seen = set()
    for rec in records:
        seen |= rec.days
    return len(seen)


def holiday_weeks(records):
    """Weeks in which any public holiday was worked."""
    for rec in ordered(records):
        if rec.holiday_minutes > 0:
            yield rec


def weekly_averages(records, count):
    """Rolling average of pence over ``count`` weeks, as (wc, average) for each week from the count-th."""
    recs = ordered(records)
    for i in range(count - 1, len(recs)):
        window = recs[i - count + 1:i + 1]
        yield recs[i].wc, util.round_div(sum(r.pence for r in window), count)


def pay_per_hour(records):
    """Average pence per paid hour over the records, or None when no minutes were paid."""
    minutes = total_minutes(records)
    if minutes <= 0:
        return None
    return util.round_div(total_pence(records) * 60, minutes)


def bonus_by_week(bonus_rows):
    """{wc: pence} from (day, pence) bonus rows; the attendance bonus belongs to the week it is paid in."""
    out = {}
    for day, pence in bonus_rows:
        wc = dates.week_commencing(day)
        out[wc] = out.get(wc, 0) + pence
    return out
