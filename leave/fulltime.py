"""Holiday entitlement and booking checks: Full-time salaried contracts.

Entitlement is 5.6 weeks a year. For contracts with fixed weekly hours the entitlement is worked out
from the contracted minutes; otherwise it accrues on hours worked (12.07%). Booking checks stop leave
being booked on a public holiday (those are paid under PS-27 clause 8.3 instead) or beyond the
remaining balance.
"""

from datetime import date, timedelta

from paysuite.core import calendar_uk

CONTRACT = "Full-time salaried"
WEEKS = 5.6
WEEKLY_MINUTES = 2250
FIXED_HOURS = True
ACCRUAL_BASIS_POINTS = 1207


class LeaveBalance(object):
    def __init__(self, person, entitlement, taken=0):
        self.person = person
        self.entitlement = entitlement
        self.taken = taken

    def remaining(self):
        return self.entitlement - self.taken


def yearly_entitlement(weekly_minutes=None):
    minutes = WEEKLY_MINUTES if weekly_minutes is None else weekly_minutes
    return int(round(minutes * WEEKS))


def accrued_on(worked_minutes):
    return (worked_minutes * ACCRUAL_BASIS_POINTS * 2 + 10000) // 20000


def entitlement_for(person, worked_minutes=0, weekly_minutes=None):
    if FIXED_HOURS:
        return LeaveBalance(person, yearly_entitlement(weekly_minutes))
    return LeaveBalance(person, accrued_on(worked_minutes))


def booking_days(first, last):
    day = first
    while day <= last:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


def check_booking(balance, first, last, minutes_per_day):
    problems = []
    needed = 0
    for day in booking_days(first, last):
        if calendar_uk.is_bank_holiday(day.isoformat()) or calendar_uk.is_christmas_day(day.isoformat()):
            problems.append("%s is a public holiday" % day.isoformat())
            continue
        needed += minutes_per_day
    if needed > balance.remaining():
        problems.append("needs %d minutes, %d left" % (needed, balance.remaining()))
    return problems


def book(balance, first, last, minutes_per_day):
    problems = check_booking(balance, first, last, minutes_per_day)
    if problems:
        return problems
    for _ in booking_days(first, last):
        balance.taken += minutes_per_day
    return []


def statement(balance, year=2026):
    return ["HOLIDAY STATEMENT %s %d" % (balance.person, year),
            "  CONTRACT      %s" % CONTRACT,
            "  ENTITLEMENT   %d:%02d" % divmod(balance.entitlement, 60),
            "  TAKEN         %d:%02d" % divmod(balance.taken, 60),
            "  REMAINING     %d:%02d" % divmod(balance.remaining(), 60)]


def example():
    balance = entitlement_for("E1001", worked_minutes=96000, weekly_minutes=2250)
    book(balance, date(2026, 8, 24), date(2026, 8, 28), 450)
    return statement(balance)


# ---------------------------------------------------------------------------------------- carry over
CARRY_OVER_MINUTES = 2250


def carry_over(balance):
    """Minutes carried into next year (capped)."""
    left = balance.remaining()
    if left <= 0:
        return 0
    return min(left, CARRY_OVER_MINUTES)


def new_year(balance, worked_minutes=0, weekly_minutes=None):
    fresh = entitlement_for(balance.person, worked_minutes, weekly_minutes)
    fresh.entitlement += carry_over(balance)
    return fresh


# ------------------------------------------------------------------------------- sickness overlap
def sick_during_leave(booked_days, sick_days):
    """Days of booked leave covered by a fit note: those are given back (Working Time Regulations)."""
    sick = set(sick_days)
    return [day for day in booked_days if day in sick]


def give_back(balance, days, minutes_per_day):
    balance.taken = max(0, balance.taken - len(days) * minutes_per_day)
    return balance


# --------------------------------------------------------------------------------------------- TOIL
TOIL_RATE_PERCENT = 150


def toil_earned(overtime_minutes):
    """Time off in lieu earned for unpaid overtime (supervisors only)."""
    return overtime_minutes * TOIL_RATE_PERCENT // 100


def toil_statement(person, earned, taken):
    return ["TOIL %s" % person, "  EARNED  %d:%02d" % divmod(earned, 60), "  TAKEN   %d:%02d" % divmod(taken, 60),
            "  BALANCE %d:%02d" % divmod(earned - taken, 60)]


def holiday_pay_rate(weekly_pay_history):
    """Average weekly pay over the last 52 paid weeks (holiday pay reference period)."""
    paid = [amount for amount in weekly_pay_history if amount > 0][-52:]
    if not paid:
        return 0
    return (sum(paid) * 2 + len(paid)) // (2 * len(paid))
