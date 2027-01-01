"""Grade A2 (senior operative) pay on normal days. Split from A1 in issue 2."""

from paysuite.calc import agency as agency_rules


def _to_whole_pence(amount_x120):
    return (2 * amount_x120 + 120) // 240


def basic(minutes, rate):
    return _to_whole_pence(minutes * rate * 2)


def extra(minutes, rate, agency):
    halves = agency_rules.overtime_factor(agency)
    return _to_whole_pence(minutes * rate * halves) if minutes else 0
