"""Pay period (PS-27 clause 5.3).

The pay period is a fortnight. Its first day is the Monday of the week in which the earliest accepted
shift starts; it ends 13 days later.
"""

from datetime import date

PERIOD_DAYS = 14


def period_for(first_day):
    """(first, last) day ordinals of the pay period that starts with the week of ``first_day``."""
    monday = first_day - date.fromordinal(first_day).weekday()
    return monday, monday + PERIOD_DAYS - 1


def period_of_staff(staff):
    """Pay period covering every accepted shift, or None when there are none."""
    starts = [line.day for emp in staff for line in emp.lines]
    if not starts:
        return None
    return period_for(min(starts))


def period_label(period):
    if period is None:
        return "NONE"
    return "%s TO %s" % (date.fromordinal(period[0]).isoformat(), date.fromordinal(period[1]).isoformat())
