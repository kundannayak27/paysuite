"""Processing date for the BACS file (PS-27 clause 14.2).

The bank needs the last day of the pay period as the processing date. Worked out here from the shifts
rather than from the payslip run, so the BACS writer can run on its own (it used to run on the
treasury server). The pay period (clause 5.3) is two pay weeks, starting with the pay week of the
earliest shift; pay weeks are ISO weeks here.
"""

from datetime import date

DAYS_IN_PERIOD = 14


def last_day_of_period(staff):
    """Day ordinal of the last day of the pay period, or None when nobody has a shift."""
    earliest = min((line.day for emp in staff for line in emp.lines), default=None)
    if earliest is None:
        return None
    iso_year, iso_week, iso_day = date.fromordinal(earliest).isocalendar()
    first = date.fromisocalendar(iso_year, iso_week, 1).toordinal()
    return first + DAYS_IN_PERIOD - 1
