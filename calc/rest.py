"""Daily rest premium (PS-27 clause 7.5).

When a shift starts on a later day than the previous shift and less than ``rest_gap`` minutes after
the previous shift ended, the employee has not had the daily rest they are entitled to and is paid a
flat premium -- at most ``rest_cap`` times in a pay period and ``rest_annual_limit`` times in a tax year
(counting the premiums already in the year-to-date store), and never to agency staff.
"""

from paysuite import settings
from paysuite.calc import agency as agency_rules


class RestTracker(object):
    def __init__(self, agency, earlier_this_year=0):
        self.agency = agency
        self.earlier_this_year = earlier_this_year
        self.previous_end = None
        self.previous_day = None
        self.paid_count = 0

    def short_rest(self, start, day):
        """True when a shift starting at ``start`` on ``day`` follows too short a rest."""
        if self.previous_end is None or day == self.previous_day:
            return False
        return start - self.previous_end < settings.SETTINGS.rest_gap

    def premium(self, start, day):
        """Premium in pence for a shift starting at ``start`` on ``day`` (does not record the shift)."""
        cfg = settings.SETTINGS
        if not self.short_rest(start, day):
            return 0
        if not agency_rules.gets_rest_premium(self.agency):
            return 0
        if self.paid_count >= cfg.rest_cap:
            return 0
        if self.earlier_this_year + self.paid_count >= cfg.rest_annual_limit:
            return 0
        self.paid_count += 1
        return cfg.rest_premium

    def record(self, end, day):
        self.previous_end = end
        self.previous_day = day
