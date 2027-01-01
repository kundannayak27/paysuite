"""PS-27 issue 2 implementation (paysuite 5.2): Daily rest premium (PS-27 clause 7.5).

DEPRECATED -- kept for re-running issue 2 periods (back pay, audit requests). Imported by
``compat.v2`` so that ``paysuite.compat.v2.run_issue2`` keeps working. Do not change: the outputs must
match the archived issue 2 reports.

Originally calc.rest.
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
