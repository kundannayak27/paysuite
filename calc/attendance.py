"""Attendance rules: consecutive working days (PS-27 clause 6.4) and the attendance bonus (clause 7.6).

A day counts as worked when a shift starts on it. The streak goes up by one for each shift on the
calendar day after the previous shift's day, stays the same for a second shift on the same day, and
starts again at 1 after a gap. From the ``consecutive_days``-th day of a streak every paid minute is
overtime.

Direct staff who start shifts on at least ``attendance_days`` different days in the pay period get a
flat bonus. It is part of gross pay and is costed to the employee's main cost centre.
"""


from paysuite import settings


class StreakCounter(object):
    def __init__(self):
        self.last_day = None
        self.streak = 0

    def add(self, day):
        """Record a shift starting on ``day`` and return the streak length including it."""
        if self.last_day is not None and day == self.last_day:
            pass
        elif self.last_day is not None and day == self.last_day + 1:
            self.streak += 1
        else:
            self.streak = 1
        self.last_day = day
        return self.streak

    def is_seventh(self):
        return self.streak >= settings.SETTINGS.consecutive_days


from paysuite.calc import agency as agency_rules


def days_worked(lines):
    return len(set(line.day for line in lines))


def attendance_bonus(lines, agency):
    cfg = settings.SETTINGS
    if not agency_rules.gets_attendance_bonus(agency):
        return 0
    if days_worked(lines) >= cfg.attendance_days:
        return cfg.attendance_pay
    return 0
