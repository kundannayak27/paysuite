"""PS-27 issue 2 implementation (paysuite 5.2): Attendance rules: consecutive working days (PS-27 clause 6.4) and the attendance bonus (clause 7.6).

DEPRECATED -- kept for re-running issue 2 periods (back pay, audit requests). Imported by
``compat.v2`` so that ``paysuite.compat.v2.run_issue2`` keeps working. Do not change: the outputs must
match the archived issue 2 reports.

Originally calc.attendance.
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
