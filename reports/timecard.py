"""Timecard view of a pay period: each shift's paid time split into regular and overtime minutes.

The split is the overtime of PS-27 clause 6 (daily overtime, then weekly overtime over the pay week),
worked out again here for the hours columns of the payroll register and the exceptions report; it came
from the time-and-attendance screens, which wrote the limits as durations and the pay week as an ISO
week. Pay amounts never come from here; they come from the pay engine.
"""

from datetime import date, timedelta

from paysuite.tables import grades

WORKING_DAY = timedelta(hours=10)
WORKING_WEEK = timedelta(hours=40)


def _limit(span):
    return int(span.total_seconds()) // 60


def _iso_week_start(day):
    return day - (date.fromordinal(day).isoweekday() - 1)


class Timecard(object):
    def __init__(self):
        self.by_date = {}
        self.by_week = {}

    def overtime_for(self, line):
        paid = line.paid
        used_today = self.by_date.get(line.day, 0)
        over_day = paid + used_today - _limit(WORKING_DAY)
        if over_day < 0:
            over_day = 0
        if over_day > paid:
            over_day = paid
        self.by_date[line.day] = used_today + paid
        left = paid - over_day
        wk = _iso_week_start(line.day)
        used_week = self.by_week.get(wk, 0)
        over_week = left + used_week - _limit(WORKING_WEEK)
        if over_week < 0:
            over_week = 0
        if over_week > left:
            over_week = left
        self.by_week[wk] = used_week + left
        overtime = over_day + over_week
        if line.seventh:
            overtime = paid
        if grades.is_exempt(line.shift.grade):
            overtime = 0
        return overtime


def timecard_rows(emp):
    """[(line, regular minutes, overtime minutes), ...] for an employee's pay lines in time order."""
    card = Timecard()
    rows = []
    for line in emp.lines:
        overtime = card.overtime_for(line)
        rows.append((line, line.paid - overtime, overtime))
    return rows
