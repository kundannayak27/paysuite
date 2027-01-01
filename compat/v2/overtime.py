"""PS-27 issue 2 implementation (paysuite 5.2): Overtime (PS-27 clause 6).

DEPRECATED -- kept for re-running issue 2 periods (back pay, audit requests). Imported by
``compat.v2`` so that ``paysuite.compat.v2.run_issue2`` keeps working. Do not change: the outputs must
match the archived issue 2 reports.

Originally calc.overtime.
"""


from paysuite import settings
from paysuite.core import dates


class OvertimeTracker(object):
    """Running daily and weekly totals for one employee."""

    def __init__(self, daily_limit=None, weekly_limit=None):
        cfg = settings.SETTINGS
        self.daily_limit = cfg.daily_ot_limit if daily_limit is None else daily_limit
        self.weekly_limit = cfg.weekly_ot_limit if weekly_limit is None else weekly_limit
        self.day_used = {}
        self.week_used = {}

    def week_key(self, day):
        return dates.week_commencing(day)

    def daily_part(self, day, paid):
        used = self.day_used.get(day, 0)
        over = max(0, min(paid, used + paid - self.daily_limit))
        self.day_used[day] = used + paid
        return over

    def weekly_part(self, day, minutes):
        week = self.week_key(day)
        used = self.week_used.get(week, 0)
        over = max(0, min(minutes, used + minutes - self.weekly_limit))
        self.week_used[week] = used + minutes
        return over

    def add_shift(self, day, paid):
        """Overtime minutes (daily plus weekly) for a shift of ``paid`` minutes starting on ``day``."""
        daily = self.daily_part(day, paid)
        remaining = paid - daily
        weekly = self.weekly_part(day, remaining)
        return daily + weekly


def weekly_overtime(shifts_paid):
    """Overtime for a list of (day, paid) pairs. Kept for the old unit tests."""
    tracker = OvertimeTracker()
    return [tracker.add_shift(day, paid) for day, paid in shifts_paid]
