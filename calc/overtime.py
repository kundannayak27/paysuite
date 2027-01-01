"""Overtime (PS-27 clause 6).

Daily overtime is the part of a shift's paid time that takes the employee's paid time for the day
(the day the shift starts) over the daily threshold. Weekly overtime is then worked out on what is
left of the shift: the part of it that takes the week's non-overtime minutes over the weekly
threshold. Shifts are taken in time order.

The seventh consecutive day rule (clause 6.4) and the exemption for supervisors (clause 6.7) are
applied on top of this by the engine.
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
