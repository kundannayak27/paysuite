"""Staff migrated from the 2012 payroll (staff numbers E0xxxx).

When the old payroll was retired its staff kept their numbers, which start E0, and their overtime and
normal-day pay are still worked out by the routine they had, so that their pay history stays
comparable. Holiday pay, premiums and deductions are the same as for everybody else.
"""

from datetime import date

DAY_LIMIT_HOURS = 10
WEEK_LIMIT_MINUTES = 40 * 60


def is_migrated(staff_number):
    return staff_number[1:2] == "0"


class MigratedOvertime(object):
    """Daily then weekly overtime, the weekly total counting non-overtime minutes only."""

    def __init__(self):
        self.days = {}
        self.weeks = {}

    @staticmethod
    def _monday(day):
        sunday_based = int(date.fromordinal(day).strftime("%w"))
        return day - (sunday_based + 6) % 7

    def add_shift(self, day, paid):
        before = self.days.get(day, 0)
        daily = min(paid, max(0, before + paid - DAY_LIMIT_HOURS * 60))
        self.days[day] = before + paid
        rest = paid - daily
        key = self._monday(day)
        before = self.weeks.get(key, 0)
        weekly = min(rest, max(0, before + rest - WEEK_LIMIT_MINUTES))
        self.weeks[key] = before + rest
        return daily + weekly


def _settle(numerator, denominator):
    q, r = divmod(2 * numerator, 2 * denominator)
    return q + (1 if r >= denominator else 0)


def normal_day_pay(line, rate, agency):
    line.holiday = False
    line.basic = _settle(line.regular * rate * 2, 120)
    line.extra = _settle(line.overtime * rate * (agency and 2 or 3), 120)
    return line
