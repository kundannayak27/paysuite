"""Holiday pay: the reference period and the week's pay it gives.

Holiday pay for a week of statutory leave is the average pay for a week taken over the 52 paid weeks
before the leave begins. A week in which nothing was earned is not counted and is not a gap in the
average; the count carries on into the weeks before it, up to a limit of 104 weeks back. A person
with less than 52 weeks of service is averaged over the weeks they have. Someone with no pay history
at all is paid at their contracted rate.

``collect`` is the generator that walks back through the weeks; the rest are built on it.
"""

from paysuite.accrual import constants as K
from paysuite.accrual import util, weeks
from paysuite.core import dates
from paysuite.tables import grades

# before the 6 April 2020 change the reference period was 12 weeks
_OLD_PERIOD_ENDS = util.day_from_text("2020-04-05")
OLD_REFERENCE_WEEKS = 12


class RefWeek(object):
    """One week looked at while building a reference period."""

    __slots__ = ("wc", "pence", "minutes", "counted", "why")

    def __init__(self, wc, pence, minutes, counted, why=""):
        self.wc = wc
        self.pence = pence
        self.minutes = minutes
        self.counted = counted
        self.why = why

    def __repr__(self):
        return "RefWeek(%s %s%s)" % (dates.day_text(self.wc), self.pence, "" if self.counted else " skipped")


class RefResult(object):
    """The outcome for one leave start date."""

    def __init__(self, staff, leave_start, limit):
        self.staff = staff
        self.leave_start = leave_start
        self.limit = limit
        self.counted = []
        self.skipped = []
        self.avg_week_pence = 0
        self.avg_week_minutes = 0
        self.fallback = False
        self.notes = []

    @property
    def n(self):
        return len(self.counted)

    @property
    def total_pence(self):
        return sum(w.pence for w in self.counted)

    @property
    def total_minutes(self):
        return sum(w.minutes for w in self.counted)

    @property
    def short(self):
        return not self.fallback and self.n < self.limit

    @property
    def hourly_pence(self):
        """Average pence per paid hour over the counted weeks; None when no minutes were paid."""
        if self.total_minutes <= 0:
            return None
        return util.round_div(self.total_pence * 60, self.total_minutes)

    def __repr__(self):
        return "RefResult(%s %d weeks avg %d)" % (self.staff, self.n, self.avg_week_pence)


# --- walking back --------------------------------------------------------------------------------------

def limit_for_day(leave_start):
    """52 weeks since April 2020, 12 weeks before."""
    if leave_start <= _OLD_PERIOD_ENDS:
        return OLD_REFERENCE_WEEKS
    return K.REFERENCE_WEEKS


def elements_for(include_overtime=True):
    if include_overtime:
        return K.REFERENCE_ELEMENTS
    return tuple(name for name in K.REFERENCE_ELEMENTS if name != "extra")


def first_reference_week(leave_start):
    """Monday of the pay week before the one the leave starts in."""
    return dates.week_commencing(leave_start) - 7


def collect(index, leave_start, limit=K.REFERENCE_WEEKS, lookback=K.LOOKBACK_WEEKS, service_start=None):
    """Yield RefWeeks going back from the week before ``leave_start``.

    Unpaid weeks come out with ``counted`` False. The walk stops when ``limit`` weeks have been
    counted, when it has gone ``lookback`` weeks, or when it passes the start of service.
    """
    counted = 0
    for wc in weeks.walk_back(first_reference_week(leave_start), lookback):
        if service_start is not None and wc + 6 < service_start:
            return
        rec = index.get(wc)
        if rec.paid:
            counted += 1
            yield RefWeek(wc, rec.pence, rec.minutes, True)
        else:
            why = "no pay" if rec.source == weeks.SRC_FILL else "nil pay"
            yield RefWeek(wc, 0, rec.minutes, False, why)
        if counted >= limit:
            return


# --- averaging -------------------------------------------------------------------------------------------

def _mean(pence_list):
    return util.round_div(sum(pence_list), len(pence_list))


def _trimmed(pence_list):
    """Mean without the highest and lowest week. Proposed in 2019 for volatile pay; never adopted."""
    if len(pence_list) < 5:
        return _mean(pence_list)
    middle = sorted(pence_list)[1:-1]
    return _mean(middle)


def _median(pence_list):
    ordered = sorted(pence_list)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return util.round_div(ordered[mid - 1] + ordered[mid], 2)


AVERAGERS = {
    "mean": _mean,
    "trim": _trimmed,
    "median": _median,
}


def average_week(counted, how="mean"):
    if not counted:
        return 0
    return AVERAGERS[how]([w.pence for w in counted])


def average_minutes(counted):
    if not counted:
        return 0
    return util.round_div(sum(w.minutes for w in counted), len(counted))


def fallback_week_pence(contract):
    """Week's pay at the contract rate, for someone with no history."""
    rate = contract.hourly_pence() if contract is not None else None
    if rate is None:
        rate = grades.GRADE_RATES["A1"]
    minutes = contract.week_minutes if contract is not None else K.DEFAULT_WEEK_MINUTES
    return util.round_div(rate * minutes, 60)


def reference_for(staff, index, leave_start, contract=None, how="mean", include_overtime=True,
                  extras=None):
    """Work out the reference period result for ``staff`` for leave starting on ``leave_start``.

    ``index`` is a ``weeks.WeekIndex``. ``extras`` maps a Monday to pence of pay that belongs to the
    week but is not in the pay lines (a bonus paid late, say); it is added before the test for a paid
    week. ``include_overtime`` only matters if the index was built with the default elements.
    """
    limit = limit_for_day(leave_start)
    res = RefResult(staff, leave_start, limit)
    start = contract.start_day if contract is not None else None
    for item in collect(_with_extras(index, extras), leave_start, limit, K.LOOKBACK_WEEKS, start):
        if item.counted:
            res.counted.append(item)
        else:
            res.skipped.append(item)
    if not res.counted:
        res.fallback = True
        res.avg_week_pence = fallback_week_pence(contract)
        res.avg_week_minutes = contract.week_minutes if contract is not None else K.DEFAULT_WEEK_MINUTES
        res.notes.append("no pay history; contract rate used")
        return res
    res.avg_week_pence = average_week(res.counted, how)
    res.avg_week_minutes = average_minutes(res.counted)
    if res.short:
        res.notes.append("%d of %d weeks" % (res.n, res.limit))
    if res.skipped:
        res.notes.append("%d unpaid weeks skipped" % len(res.skipped))
    return res


def _with_extras(index, extras):
    if not extras:
        return index
    merged = weeks.merge_maps(dict((r.wc, r) for r in index), _extra_records(extras))
    return weeks.WeekIndex(merged.values())


def _extra_records(extras):
    out = {}
    for wc, pence in extras.items():
        rec = weeks.WeekRecord(dates.week_commencing(wc), weeks.SRC_HISTORY)
        rec.pence = pence
        out[rec.wc] = rec
    return out


# --- from a reference result to pay -------------------------------------------------------------------------

def pay_for_days(result, contract, hundredths):
    """Holiday pay for ``hundredths`` of a day's leave: a week's pay divided by the working days in it."""
    return util.round_div(result.avg_week_pence * hundredths, 10 * contract.tenths_days)


def pay_for_minutes(result, contract, minutes, how="week"):
    """Holiday pay for leave expressed in minutes.

    ``how`` is "week" (share of the average week, by the contracted week) or "hour" (the average
    hourly rate over the counted weeks times the minutes).
    """
    if how == "hour":
        rate = result.hourly_pence
        if rate is None:
            rate = _fallback_rate(contract)
        return util.round_div(rate * minutes, 60)
    return util.round_div(result.avg_week_pence * minutes, contract.week_minutes)


def _fallback_rate(contract):
    rate = contract.hourly_pence() if contract is not None else None
    return rate if rate is not None else grades.GRADE_RATES["A1"]


class LeaveTaken(object):
    """A block of leave taken: a day, how long, and a free note."""

    __slots__ = ("day", "minutes", "note")

    def __init__(self, day, minutes, note=""):
        self.day = day
        self.minutes = minutes
        self.note = note

    def __repr__(self):
        return "LeaveTaken(%s %d)" % (dates.day_text(self.day), self.minutes)


def leave_pay_lines(staff, index, contract, taken, how="week"):
    """Yield (LeaveTaken, pence) for each block of leave, each priced from its own reference period.

    Leave in the same pay week is priced from the same reference period, so the result for a week is
    kept and reused.
    """
    cache = {}
    for item in sorted(taken, key=lambda t: t.day):
        wc = dates.week_commencing(item.day)
        if wc not in cache:
            cache[wc] = reference_for(staff, index, item.day, contract)
        yield item, pay_for_minutes(cache[wc], contract, item.minutes, how)


def avg_period_pence(result):
    """Average pay for a two-week pay period."""
    return result.avg_week_pence * 2


def uplift_over_basic(result, contract):
    """How much the average week is above (positive) or below the contract rate week, in pence."""
    return result.avg_week_pence - fallback_week_pence(contract)


# --- reporting ------------------------------------------------------------------------------------------------

def explain(result):
    """Lines of text that show how the average was reached (for the payroll queries desk)."""
    yield "%s: leave from %s, %d week reference period" % (
        result.staff, dates.day_text(result.leave_start), result.limit)
    if result.fallback:
        yield "  no paid weeks found; week of %s at contract rate" % util.pence_text(result.avg_week_pence)
        return
    for week in result.counted:
        yield "  %s  %9s  %6s" % (dates.day_text(week.wc), util.pence_text(week.pence), util.hm(week.minutes))
    shown = result.skipped[:6]
    for week in shown:
        yield "  %s  skipped (%s)" % (dates.day_text(week.wc), week.why)
    if len(result.skipped) > len(shown):
        yield "  ... and %d more weeks skipped, back to %s" % (
            len(result.skipped) - len(shown), dates.day_text(result.skipped[-1].wc))
    yield "  %d weeks, %s in all" % (result.n, util.pence_text(result.total_pence))
    yield "  average week %s" % util.pence_text(result.avg_week_pence)
    for note in result.notes:
        yield "  note: %s" % note


def skipped_weeks_text(result):
    return ", ".join(dates.day_text(w.wc) for w in result.skipped)


def weeks_needed(index, leave_start, service_start=None):
    """How many weeks back the reference period had to reach (counted plus skipped)."""
    items = list(collect(index, leave_start, limit_for_day(leave_start), K.LOOKBACK_WEEKS, service_start))
    return len(items)


# The 13 week average was the rule for Directive leave between 2009 and 2020 case law. Retained for
# the back-pay calculator, which needs to re-price old leave.
def thirteen_week_average(index, leave_start):
    got = [w for w in collect(index, leave_start, 13, 26)]
    paid = [w for w in got if w.counted]
    if not paid:
        return 0
    return util.round_div(sum(w.pence for w in paid), len(paid))


# --- later additions ---------------------------------------------------------------------------------------------

class ReferenceCache(object):
    """Remembers reference results so that a payroll run pricing many leave days for many people does
    not walk the weeks again for each one. Keyed by staff and the Monday of the week the leave is in."""

    def __init__(self, indexes, contracts):
        self._indexes = indexes          # {staff: WeekIndex}
        self._contracts = contracts      # ContractBook
        self._seen = {}
        self.hits = 0
        self.misses = 0

    def get(self, staff, leave_start):
        key = (staff, dates.week_commencing(leave_start))
        if key in self._seen:
            self.hits += 1
            return self._seen[key]
        self.misses += 1
        index = self._indexes.get(staff) or weeks.WeekIndex([])
        res = reference_for(staff, index, leave_start, self._contracts.on(staff, leave_start))
        self._seen[key] = res
        return res

    def drop(self, staff):
        for key in [k for k in self._seen if k[0] == staff]:
            del self._seen[key]


def weekly_table(index, first_wc, last_wc):
    """Rows (wc text, pence, minutes, paid?) for a run of weeks, for the queries desk."""
    for rec in weeks.fill_gaps(list(index), first_wc, last_wc):
        yield dates.day_text(rec.wc), rec.pence, rec.minutes, rec.paid


def leave_span_pay(staff, index, contract, first_day, last_day, per_day_minutes=None, how="week"):
    """Holiday pay for leave on every working day from first_day to last_day.

    Weekends are skipped when the contract works five days or fewer (a person on 4 days has their
    rest days handled by the rota, so only Monday to Friday are counted here). Returns (pence, days).
    """
    minutes = per_day_minutes if per_day_minutes is not None else contract.day_minutes
    total = 0
    counted = 0
    cache = {}
    day = first_day
    while day <= last_day:
        if dates.weekday(day) < 5 or contract.tenths_days > 50:
            wc = dates.week_commencing(day)
            if wc not in cache:
                cache[wc] = reference_for(staff, index, day, contract)
            total += pay_for_minutes(cache[wc], contract, minutes, how)
            counted += 1
        day += 1
    return total, counted


def weeks_with_sickness(index, leave_start, sick_weeks):
    """Reference weeks when some weeks are sick weeks (statutory sick pay is not normal pay for this
    purpose, so those weeks do not count and the walk carries on back). ``sick_weeks`` is a set of
    Mondays. Yields RefWeek like ``collect``, with the sick ones marked skipped."""
    counted = 0
    for wc in weeks.walk_back(first_reference_week(leave_start), K.LOOKBACK_WEEKS):
        rec = index.get(wc)
        if wc in sick_weeks:
            yield RefWeek(wc, 0, rec.minutes, False, "sick")
        elif rec.paid:
            counted += 1
            yield RefWeek(wc, rec.pence, rec.minutes, True)
        else:
            yield RefWeek(wc, 0, rec.minutes, False, "nil pay")
        if counted >= limit_for_day(leave_start):
            return


def difference_to_flat(result, contract):
    """Average week minus the contract-rate week, as a percentage in basis points of the latter."""
    flat = fallback_week_pence(contract)
    if flat == 0:
        return 0
    return util.round_div((result.avg_week_pence - flat) * 10000, flat)
