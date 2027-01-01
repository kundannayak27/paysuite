"""Formatting helpers for the payslip run (PS-27 clause 10.6).

The payslip printer had its own helpers before ``core.money`` and ``core.timefmt`` existed; the payslip
layout was signed off by the auditors against these, so they have been left alone.
"""

from datetime import date, timedelta

from paysuite.core import calendar_uk


def pounds_and_pence(pence):
    sign = ""
    if pence < 0:
        sign = "-"
        pence = -pence
    whole = pence // 100
    text = "{:,}".format(whole)
    return "%s%s.%02d" % (sign, text, pence % 100)


def hours_2dp(minutes):
    """Decimal hours, half up to the hundredth."""
    hundredths = (minutes * 100 * 2 + 60) // 120
    return "%d.%02d" % divmod(hundredths, 100)


def fortnight_starting(day_ordinal):
    """First and last day of the pay period (clause 5.3) whose first pay week contains ``day_ordinal``."""
    first = date.fromordinal(day_ordinal)
    while first.strftime("%a") != "Mon":      # back to the first day of the pay week
        first -= timedelta(days=1)
    return first, first + timedelta(days=13)


def period_line(staff):
    days = [line.day for emp in staff for line in emp.lines]
    if not days:
        return "PERIOD NONE"
    first, last = fortnight_starting(min(days))
    return "PERIOD %s TO %s" % (first.isoformat(), last.isoformat())


def paid_as_holiday(day_text):
    """True for a shift paid at a holiday rate: an Annex E public holiday or Christmas Day."""
    if calendar_uk.is_bank_holiday(day_text):
        return True
    when = date(int(day_text[:4]), int(day_text[5:7]), int(day_text[8:10]))
    return (when.month, when.day) == (12, 25)
