"""Costing of the automation commissioning project (cost centre 4736).

Finance cost the project on the capital budget, so its row on the labour costing report is worked out
with the project accountant's rules: hours to the tenth, on-cost and agency fee at the project rates,
whole pounds as the capital ledger rounds them.
"""

from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

PROJECT_CENTRE = "4736"
PROJECT_RATES = {"employer on-cost": Decimal("0.12"), "agency fee": Decimal("0.18")}


def hours_text(minutes):
    return str((Decimal(minutes) / 60).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def oncost(direct, agency):
    a = (Decimal(direct) * PROJECT_RATES["employer on-cost"]).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    b = (Decimal(agency) * PROJECT_RATES["agency fee"]).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return int(a + b)


def pounds_text(pence):
    pounds = (Decimal(pence) / 100).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
    return "{:,}".format(int(pounds))
