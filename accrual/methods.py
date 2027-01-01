"""Accrual methods.

Three ways of working out how much leave has been earned:

    PCT      12.07% of the minutes worked (irregular hours and shift workers)
    PRORATA  the contract's 5.6 weeks, earned evenly over the days of service (regular hours)
    ANNUAL   annualised hours: the leave is part of a fixed annual total and is earned as the
             hours that make up the rest of that total are worked

``METHODS`` is the dispatch table; ``accrue_period`` is the entry point the rest of the suite uses.
Everything returned is in minutes of entitlement.
"""

from paysuite.accrual import constants as K
from paysuite.accrual import leaveyear, util


class Ctx(object):
    """What a method needs to know about the period it is accruing for."""

    __slots__ = ("year", "first", "last", "worked", "so_far", "starter_rule")

    def __init__(self, year, first, last, worked, so_far=0, starter_rule=False):
        self.year = year            # LeaveYear
        self.first = first          # first and last day of the chunk being accrued
        self.last = last
        self.worked = worked        # minutes worked in the chunk
        self.so_far = so_far        # minutes already accrued earlier in the same leave year
        self.starter_rule = starter_rule


class AccrualResult(object):
    __slots__ = ("staff", "year", "first", "last", "method", "worked", "minutes", "capped", "notes")

    def __init__(self, staff, year, first, last, method, worked, minutes):
        self.staff = staff
        self.year = year
        self.first = first
        self.last = last
        self.method = method
        self.worked = worked
        self.minutes = minutes
        self.capped = False
        self.notes = []

    def __repr__(self):
        return "AccrualResult(%s %s %d min)" % (self.staff, self.method, self.minutes)


# --- the methods themselves --------------------------------------------------------------------------

def _pct_hours(contract, ctx):
    return util.round_div(ctx.worked * K.ACCRUAL_BP, 10000)


def _pro_rata(contract, ctx):
    """Statutory minutes for the days of the chunk that fall in service, over the length of the year."""
    lo = max(ctx.first, contract.start_day) if contract.start_day is not None else ctx.first
    hi = min(ctx.last, contract.end_day) if contract.end_day is not None else ctx.last
    if hi < lo:
        return 0
    days = hi - lo + 1
    if ctx.starter_rule:
        return _starter_twelfths(contract, ctx)
    return util.round_div(contract.statutory_minutes() * days, ctx.year.length)


def _starter_twelfths(contract, ctx):
    """First-year rule: a twelfth of the year's leave for each completed month of service."""
    months = leaveyear.whole_months_served(contract, ctx.year, ctx.last)
    earned = util.round_div(contract.statutory_minutes() * months, 12)
    return max(0, earned - ctx.so_far)


def _annualised(contract, ctx):
    total = annualised_leave_minutes(contract)
    planned = contract.annual_minutes - total
    if planned <= 0:
        return 0
    earned = util.round_div(total * ctx.worked, planned)
    room = max(0, total - ctx.so_far)
    return min(earned, room)


def _nothing(contract, ctx):
    return 0


METHODS = {
    K.METHOD_PCT_HOURS: _pct_hours,
    K.METHOD_PRO_RATA: _pro_rata,
    K.METHOD_ANNUALISED: _annualised,
    K.METHOD_NONE: _nothing,
}

DESCRIPTIONS = {
    K.METHOD_PCT_HOURS: "12.07% of hours worked",
    K.METHOD_PRO_RATA: "pro rata of 5.6 weeks",
    K.METHOD_ANNUALISED: "annualised hours",
    K.METHOD_NONE: "none (rolled up)",
}


def describe(code):
    return DESCRIPTIONS.get(code, "unknown method %s" % code)


def annualised_leave_minutes(contract):
    """Leave inside an annualised hours total: 5.6 weeks out of 52 of the annual minutes."""
    return util.round_div(contract.annual_minutes * K.STATUTORY_TENTHS, 520)


# --- caps and rounding ------------------------------------------------------------------------------------

def year_cap(contract):
    """Most that can be accrued in one leave year: 28 days, or 5.6 weeks if that is less."""
    return contract.statutory_minutes() if contract.method != K.METHOD_PCT_HOURS else \
        K.STATUTORY_CAP_DAYS * contract.day_minutes


def cap_accrual(contract, so_far, wanted):
    """Trim ``wanted`` so that so_far + wanted does not pass the yearly cap. Returns (minutes, capped)."""
    room = max(0, year_cap(contract) - so_far)
    if wanted > room:
        return room, True
    return wanted, False


def round_to_half_day(minutes, day_minutes):
    """Part days of statutory leave are rounded UP to the next half day (WTR reg 13)."""
    half = day_minutes // 2
    if half <= 0:
        return minutes
    return util.ceil_div(minutes, half) * half


def whole_days_and_rest(minutes, day_minutes):
    """(days, minutes left over) for an amount of leave."""
    return divmod(minutes, day_minutes)


# --- the period driver ------------------------------------------------------------------------------------------

def _split_worked(chunks, worked, by_day):
    """Minutes worked in each chunk. With a per-day map, sum it; without, share by number of days."""
    if by_day is not None:
        for _year, lo, hi in chunks:
            yield sum(m for d, m in by_day.items() if lo <= d <= hi)
        return
    total_days = sum(hi - lo + 1 for _y, lo, hi in chunks)
    given = 0
    for i, (_year, lo, hi) in enumerate(chunks):
        if i == len(chunks) - 1:
            yield worked - given
        else:
            share = util.round_div(worked * (hi - lo + 1), total_days)
            given += share
            yield share


def accrue_period(contract, first_day, last_day, worked_minutes, by_day=None, so_far=None,
                  starter_rule=False):
    """Yield an AccrualResult for each leave year chunk of the period.

    ``so_far`` maps LeaveYear -> minutes already accrued in that year (needed for the caps and the
    annualised method); it is updated as results are produced, so a caller can keep one dict across
    periods.
    """
    if so_far is None:
        so_far = {}
    chunks = list(leaveyear.split_at_boundary(contract, first_day, last_day))
    shares = list(_split_worked(chunks, worked_minutes, by_day))
    method = METHODS[contract.method]
    for (year, lo, hi), worked in zip(chunks, shares):
        ctx = Ctx(year, lo, hi, worked, so_far.get(year, 0), starter_rule)
        wanted = method(contract, ctx)
        got, capped = cap_accrual(contract, ctx.so_far, wanted)
        res = AccrualResult(contract.staff, year, lo, hi, contract.method, worked, got)
        res.capped = capped
        if capped:
            res.notes.append("capped at %d" % year_cap(contract))
        if worked == 0 and got:
            res.notes.append("accrued with no hours")
        so_far[year] = ctx.so_far + got
        yield res


def total_minutes(results):
    return sum(r.minutes for r in results)


def entitlement_for_year(contract, year):
    """What a full run of the year should earn, for the statement's 'expected' column."""
    got = leaveyear.service_range(contract, year)
    if got is None:
        return 0
    days = got[1] - got[0] + 1
    if contract.method == K.METHOD_NONE:
        return 0
    if contract.method == K.METHOD_ANNUALISED:
        full = annualised_leave_minutes(contract)
    else:
        full = contract.statutory_minutes()
    return util.round_div(full * days, year.length)


def settle_year(contract, year, accrued):
    """Year-end figure for a part year: round the statutory part up to the half day, but never above the
    pro-rata entitlement for the service the person actually had plus a half day."""
    if contract.method == K.METHOD_NONE:
        return accrued
    rounded = round_to_half_day(accrued, contract.day_minutes)
    ceiling = round_to_half_day(entitlement_for_year(contract, year), contract.day_minutes)
    return min(rounded, ceiling) if ceiling else rounded


def leaver_settlement(contract, year, accrued_to_date, taken):
    """Minutes of leave owed to the leaver (positive: pay out) or owed by them (negative).

    The entitlement for the final year is the pro-rata amount up to the leaving date, rounded up to the
    half day; what has been taken is set against it. ``accrued_to_date`` is accepted so the PCT method
    can use what was really earned, which is the larger of the two for irregular hours.
    """
    entitled = entitlement_for_year(contract, year)
    if contract.method == K.METHOD_PCT_HOURS:
        # TODO(HR 2021): the larger of the two was proposed, but only what was earned is paid today
        entitled = accrued_to_date
    entitled = settle_year(contract, year, entitled)
    return entitled - taken


def lieu_days(lines):
    """Distinct public holiday dates worked in a set of pay lines (they earn a day in lieu)."""
    seen = set()
    for line in lines:
        if line.holiday:
            seen.add(line.shift.start_day_text)
    return len(seen)


def compare_methods(contract, first_day, last_day, worked_minutes):
    """Rows of (code, minutes) giving what each method would accrue for the same period.

    Used by HR when they change someone's method, to see what the change is worth. The contract passed in
    is not altered (we try each method on a copy of its fields).
    """
    rows = []
    for code in K.ALL_METHODS:
        if code == K.METHOD_ANNUALISED and contract.annual_minutes <= 0:
            continue
        probe = _copy_with_method(contract, code)
        got = total_minutes(accrue_period(probe, first_day, last_day, worked_minutes))
        rows.append((code, got))
    return rows


def _copy_with_method(contract, code):
    from paysuite.accrual.contracts import Contract
    twin = Contract(contract.staff, code, contract.start_day)
    for name in Contract.__slots__:
        if name not in ("staff", "method", "start_day"):
            setattr(twin, name, getattr(contract, name))
    return twin


# Used by the 2018 year-end sheet; the PCT figure there was rounded down to the quarter hour.
def pct_quarter_hour(minutes):
    got = util.round_div(minutes * K.ACCRUAL_BP, 10000)
    return got - got % 15


# --- projections ---------------------------------------------------------------------------------------------------

def project_year(contract, year, worked_per_week):
    """Rough yearly accrual for planning: the contract accrues evenly from ``worked_per_week`` minutes.

    Returns (weeks in service, minutes). The weeks are whole weeks between the service days (7 days = 1)
    rounded to nearest, so a part year gives a part answer.
    """
    got = leaveyear.service_range(contract, year)
    if got is None:
        return 0, 0
    days = got[1] - got[0] + 1
    n_weeks = util.round_div(days, 7)
    worked = worked_per_week * n_weeks
    probe = contract
    if contract.method == K.METHOD_PRO_RATA:
        return n_weeks, entitlement_for_year(probe, year)
    chunks = list(accrue_period(probe, got[0], got[1], worked))
    return n_weeks, total_minutes(chunks)


def months_of_accrual(contract, as_of, year=None):
    """Whole months of the current leave year served by ``as_of`` (for the starter report)."""
    if year is None:
        year = leaveyear.containing(contract, as_of)
    return leaveyear.whole_months_served(contract, year, as_of)


def starter_report(contracts, as_of):
    """Yield (staff, months served, starter-rule accrual in minutes) for contracts in their first leave
    year at ``as_of``."""
    for contract in contracts.all():
        if not contract.active_on(as_of) or contract.method != K.METHOD_PRO_RATA:
            continue
        year = leaveyear.containing(contract, as_of)
        if not leaveyear.is_first_year(contract, year):
            continue
        ctx = Ctx(year, max(year.start, contract.start_day), as_of, 0, 0, True)
        yield contract.staff, months_of_accrual(contract, as_of, year), _starter_twelfths(contract, ctx)


def weekly_equivalent(contract):
    """Annual leave expressed as weeks of the contract's own working week, to a tenth."""
    if contract.week_minutes <= 0:
        return 0
    tenths = util.round_div(contract.statutory_minutes() * 10, contract.week_minutes)
    return tenths


def bought_leave_cost(minutes, hourly_pence):
    """Pence deducted for ``minutes`` of leave an employee buys under the 2019 buy-and-sell scheme,
    at their basic hourly rate, no on-cost."""
    return util.round_div(minutes * hourly_pence, 60)
