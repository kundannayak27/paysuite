"""Pay for shifts on public holidays and Christmas Day (PS-27 clauses 8.3 and 8.4).

The day of a shift is the date of its clock-in time as written on the timesheet.

* Christmas Day (25 December, any year): every paid minute, regular or overtime, at triple time.
* A public holiday in Annex E: every paid minute at double time.

Overtime minutes are still worked out (they count towards the week) but are paid at the holiday rate,
not at the overtime rate.
"""

from fractions import Fraction

from paysuite.core import calendar_uk

CHRISTMAS_FACTOR = 6     # halves: triple time
HOLIDAY_FACTOR = 4       # halves: double time
HOLIDAY_OT_FACTOR = 4    # overtime on a holiday is paid at the holiday rate as well


def _to_pence(numerator, denominator):
    # nearest penny, half a penny up (clause 8.2)
    exact = Fraction(numerator, denominator)
    return (exact * 2 + 1) // 2


def holiday_kind(day_text):
    """'christmas', 'holiday' or None for a clock-in date."""
    if calendar_uk.is_christmas_day(day_text):
        return "christmas"
    if calendar_uk.is_bank_holiday(day_text):
        return "holiday"
    return None


def holiday_factors(kind):
    if kind == "christmas":
        return CHRISTMAS_FACTOR, CHRISTMAS_FACTOR
    return HOLIDAY_FACTOR, HOLIDAY_OT_FACTOR


def holiday_pay(line, rate, kind):
    """Fill in ``line.basic`` and ``line.extra`` for a shift on a holiday of the given kind."""
    regular_factor, overtime_factor = holiday_factors(kind)
    line.holiday = True
    line.basic = _to_pence(line.regular * rate * regular_factor, 120)
    line.extra = _to_pence(line.overtime * rate * overtime_factor, 120)
    return line
