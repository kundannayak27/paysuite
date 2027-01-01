"""Back pay when a rate change is backdated.

When a pay award is agreed after the pay runs it applies to, payroll reruns the affected periods at the
new rates and pays the difference as a lump sum. This module works out the difference for one
employee and one period: the hours are taken from the original run, only the rates change.

Only the hourly-rate elements are recalculated (basic, overtime, holiday pay, night supplement and the
call-in top-up). Flat allowances, the rest premium and the attendance bonus do not depend on the rate.
"""

from paysuite.calc import agency as agency_rules
from paysuite.core import calendar_uk
from paysuite.tables import grades, sites


class RateChange(object):
    """New hourly rates per grade, in pence, effective from a day ordinal."""

    def __init__(self, effective_day, new_rates, reference=""):
        self.effective_day = effective_day
        self.new_rates = dict(new_rates)
        self.reference = reference

    def rate_for(self, grade, old_rate):
        return self.new_rates.get(grade, old_rate)

    def applies_to(self, day):
        return day >= self.effective_day


def _round(numerator, denominator):
    return (2 * numerator + denominator) // (2 * denominator)


def _element_pay(line, rate, agency):
    """Rate-dependent pay of a pay line at ``rate`` (pence per hour)."""
    day_text = line.shift.start_day_text
    if calendar_uk.is_christmas_day(day_text):
        regular_factor = overtime_factor = 6
    elif calendar_uk.is_bank_holiday(day_text):
        regular_factor = overtime_factor = 4
    else:
        regular_factor = 2
        overtime_factor = agency_rules.overtime_factor(agency)
    basic = _round(line.regular * rate * regular_factor, 120)
    extra = _round(line.overtime * rate * overtime_factor, 120)
    percent = grades.night_percent(line.shift.grade, 20)
    night = _round(line.night * rate * percent, 6000)
    callin = _round(line.callin * rate, 60)
    return basic + extra + night + callin


def _line_rate(line, change):
    grade = line.shift.grade
    location = sites.allowance_for(line.shift.site)
    paid_base = None
    # The engine may have paid a trainee at the graduate rate; recover the base rate it used.
    for candidate in (grade, grades.TRAINEE_GRADUATES_TO):
        base = grades.GRADE_RATES.get(candidate)
        if base is None:
            continue
        if line.basic and line.regular and _round(line.regular * (base + location) * 2, 120) == line.basic:
            paid_base = candidate
            break
    if paid_base is None:
        paid_base = grade
    old = grades.GRADE_RATES[paid_base] + location
    new = change.rate_for(paid_base, grades.GRADE_RATES[paid_base]) + location
    return old, new


def back_pay(emp, change):
    """(old pay, new pay, difference) in pence for the lines of ``emp`` on or after the effective day."""
    old_total = new_total = 0
    for line in emp.lines:
        if not change.applies_to(line.day):
            continue
        old_rate, new_rate = _line_rate(line, change)
        old_total += _element_pay(line, old_rate, emp.agency)
        new_total += _element_pay(line, new_rate, emp.agency)
    return old_total, new_total, new_total - old_total


def back_pay_report(staff, change):
    """Lines of the back-pay schedule for a whole run."""
    out = ["BACK PAY SCHEDULE %s" % change.reference]
    total = 0
    for emp in staff:
        if emp.agency:
            continue
        old, new, diff = back_pay(emp, change)
        if diff:
            out.append("  %-8s%12d%12d%12d" % (emp.name, old, new, diff))
            total += diff
    out.append("  %-8s%36d" % ("TOTAL", total))
    return out
