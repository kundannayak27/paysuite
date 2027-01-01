"""Grade A1 (operative) pay on normal days. Grade introduced in issue 1."""

from paysuite.calc import agency as agency_rules
from paysuite.core import rounding


def plain_time(minutes, rate):
    return rounding.round_pence(minutes * rate * 2, 120)


def premium_time(minutes, rate, agency):
    if not minutes:
        return 0
    return rounding.round_pence(minutes * rate * agency_rules.overtime_factor(agency), 120)
