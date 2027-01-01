"""Annual leave entitlement and balances.

Everything is in hundredths of an hour. 25 days at 8.00 hours is 20000.

Entitlement for a leave year (calendar year since 2021; before that April to March -- see
``legacy_year_bounds``):

    base days (25) + length of service days (1 after 5 yrs, 2 after 10)
        x contracted week / 40 hours
        x months in post / 12          (starters and leavers only, whole months, part month counts)
    + bank holiday top-up for part-timers (bank_holidays.holiday_plan)
    + approved carry over

TOIL has its own balance and is not part of any of this.
"""

from datetime import date

from paysuite.absence import abs_types, bank_holidays, states
from paysuite.absence.states import EntitlementError
from paysuite.absence.store import FULL_TIME_WEEK
from paysuite.absence.store import CarryOver, ToilEntry

BASE_DAYS = 25
SERVICE_STEPS = ((10, 2), (5, 1))        # (years, extra days), longest first
CARRY_CAP = 4000                         # five days of eight hours
CARRY_EXPIRY = (3, 31)                   # month, day in the new year
MAX_TOIL_BALANCE = 3200                  # 32 hours; HR can override with a note


def year_bounds(year):
    """First and last day ordinals of leave year ``year`` (calendar)."""
    return date(year, 1, 1).toordinal(), date(year, 12, 31).toordinal()


def legacy_year_bounds(year):
    """April-to-March leave year used up to 2020. Year 2019 means 2019-04-01 to 2020-03-31.

    Only the old import (hr_feed.convert_pre2021) needs this.
    """
    return date(year, 4, 1).toordinal(), date(year + 1, 3, 31).toordinal()


def leave_year_of(day):
    return date.fromordinal(day).year


def service_days(years):
    for threshold, extra in SERVICE_STEPS:
        if years >= threshold:
            return extra
    return 0


def months_in_post(emp, year):
    """Months of leave year ``year`` the employee is employed for (1-12). A part month counts as a month."""
    first, last = year_bounds(year)
    begin = max(first, emp.start) if emp.start else first
    end = min(last, emp.leave) if emp.leave else last
    if end < begin:
        return 0
    b = date.fromordinal(begin)
    e = date.fromordinal(end)
    return (e.year - b.year) * 12 + (e.month - b.month) + 1


def full_year_hours(emp, year):
    """Entitlement for a whole year at the employee's pattern, before part-year scaling and top-up."""
    _, last = year_bounds(year)
    days = BASE_DAYS + service_days(emp.service_years(last))
    full_time = days * 800
    num, den = emp.pattern.fraction_of_full_time()
    # integer maths, round half up to the nearest 0.25 hour
    scaled = full_time * num
    q, r = divmod(scaled, den)
    if r * 2 >= den:
        q += 1
    quarters, rem = divmod(q, 25)
    if rem >= 13:
        quarters += 1
    return quarters * 25


def year_entitlement(emp, year):
    """Dict of the parts of this year's entitlement (carry over included). Hours in hundredths."""
    base = full_year_hours(emp, year)
    months = months_in_post(emp, year)
    if months < 12:
        part = base * months
        base, rem = divmod(part, 12)
        if rem >= 6:
            base += 1
        # round up to the nearest half hour for part years (HR policy 2020-11)
        base = ((base + 49) // 50) * 50
    region = bank_holidays.region_for_site(emp.site)
    topup = 0
    if emp.pattern.is_part_time():
        topup = bank_holidays.holiday_plan(emp.pattern, year, region)["topup"]
        if months < 12:
            topup = (topup * months) // 12
    return {"base": base, "topup": topup, "months": months, "total": base + topup}


def carried_in(ledger, number, year):
    return sum(c.hours for c in ledger.carry if c.employee == number and c.year == year)


def grant_carry_over(ledger, number, year, hours, approved_by):
    """Record a carry over into ``year``. Capped at CARRY_CAP; returns the hours actually granted."""
    if hours <= 0:
        raise EntitlementError("carry over must be positive", hours=hours)
    already = carried_in(ledger, number, year)
    room = CARRY_CAP - already
    if room <= 0:
        return 0
    granted = min(room, hours)
    ledger.carry.append(CarryOver(number, year, granted, approved_by))
    return granted


def carry_expiry_day(year):
    return date(year, CARRY_EXPIRY[0], CARRY_EXPIRY[1]).toordinal()


def hours_taken(ledger, number, year, include_states=None):
    """Leave hours of types that use entitlement, in the given states, with a first day in ``year``."""
    include = include_states or states.HOLDING
    first, last = year_bounds(year)
    total = 0
    for r in ledger.requests:
        if r.employee != number or r.state not in include:
            continue
        if not abs_types.get_type(r.type_code).takes_entitlement:
            continue
        if first <= r.first <= last:
            total += r.hours
    return total


def balance(ledger, number, year, on_day=None):
    """The leave position of one employee for a year, as a dict of hundredths of an hour.

    ``on_day`` matters only for carry over: after the expiry date any carried hours that were not used
    before it are dropped. We cannot tell *which* hours were used, so the rule is applied on the totals
    -- anything taken before the expiry day eats the carried hours first.
    """
    emp = ledger.employee(number)
    ent = year_entitlement(emp, year)
    carry = carried_in(ledger, number, year)
    taken_all = hours_taken(ledger, number, year)
    if on_day is not None and on_day > carry_expiry_day(year) and carry:
        used_before = _taken_before(ledger, number, year, carry_expiry_day(year))
        carry = min(carry, used_before)
    total = ent["total"] + carry
    return {
        "entitlement": ent["total"],
        "carry": carry,
        "total": total,
        "held": taken_all,
        "left": total - taken_all,
        "months": ent["months"],
    }


def _taken_before(ledger, number, year, cutoff):
    total = 0
    for r in ledger.requests:
        if r.employee != number or r.state not in states.HOLDING:
            continue
        if not abs_types.get_type(r.type_code).takes_entitlement:
            continue
        if leave_year_of(r.first) != year:
            continue
        if r.first <= cutoff:
            total += r.hours
    return total


def check_booking(ledger, number, year, hours, allow_overdraw=False):
    """Raise EntitlementError when ``hours`` more would take the balance below zero.

    ``allow_overdraw`` is for HR: a small advance on next year's leave is allowed to a maximum of one
    day (800), with the note recorded by the caller.
    """
    bal = balance(ledger, number, year)
    after = bal["left"] - hours
    limit = -800 if allow_overdraw else 0
    if after < limit:
        raise EntitlementError("not enough leave left", short=limit - after, left=bal["left"])
    return after


def accrued_to_date(ledger, number, year, on_day):
    """Entitlement earned so far (monthly accrual), for leavers' final pay. Hundredths of an hour."""
    emp = ledger.employee(number)
    ent = year_entitlement(emp, year)
    first, last = year_bounds(year)
    on_day = min(max(on_day, first), last)
    d = date.fromordinal(on_day)
    months_done = d.month if d.day >= 28 or on_day == last else d.month - 1
    if emp.start and emp.start > first:
        months_done = max(0, months_done - (date.fromordinal(emp.start).month - 1))
    months_done = min(months_done, ent["months"])
    if ent["months"] == 0:
        return 0
    return (ent["total"] * months_done) // ent["months"]


def untaken_hours_at_leaving(ledger, number):
    """Positive: leave owed to the employee (paid out). Negative: overtaken (recovered)."""
    emp = ledger.employee(number)
    if not emp or not emp.leave:
        return 0
    year = leave_year_of(emp.leave)
    earned = accrued_to_date(ledger, number, year, emp.leave)
    taken = hours_taken(ledger, number, year, include_states=frozenset([states.APPROVED, states.TAKEN]))
    return earned - taken


# ---------------------------------------------------------------------------------------------
# TOIL
# ---------------------------------------------------------------------------------------------

class ToilBalance(object):
    """Time off in lieu for one person. Credits come from payroll (overtime opted for time off)."""

    def __init__(self, ledger, number):
        self.ledger = ledger
        self.number = number

    def entries(self):
        return sorted((t for t in self.ledger.toil if t.employee == self.number), key=lambda t: t.day)

    def total(self):
        return sum(t.hours for t in self.entries())

    def credit(self, day, hours, reason="overtime"):
        if hours <= 0:
            raise EntitlementError("TOIL credit must be positive", hours=hours)
        if self.total() + hours > MAX_TOIL_BALANCE:
            raise EntitlementError("TOIL balance would exceed the cap", cap=MAX_TOIL_BALANCE)
        e = ToilEntry(self.number, day, hours, reason)
        self.ledger.toil.append(e)
        return e

    def debit(self, day, hours, reason="taken"):
        if hours <= 0:
            raise EntitlementError("TOIL debit must be positive", hours=hours)
        if hours > self.total():
            raise EntitlementError("not enough TOIL", short=hours - self.total())
        e = ToilEntry(self.number, day, -hours, reason)
        self.ledger.toil.append(e)
        return e

    def oldest_credit_age(self, on_day):
        """Days since the oldest credit that has not been used up (FIFO)."""
        credits = [[t.day, t.hours] for t in self.entries() if t.hours > 0]
        used = -sum(t.hours for t in self.entries() if t.hours < 0)
        for item in credits:
            if used <= 0:
                break
            take = min(used, item[1])
            item[1] -= take
            used -= take
        for day, hours in credits:
            if hours > 0:
                return on_day - day
        return 0
