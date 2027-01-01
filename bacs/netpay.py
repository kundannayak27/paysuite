"""Net pay for the BACS file (PS-27 clause 14.3).

The bank file is reconciled by the treasury team against their own spreadsheet, which follows clause
11 to the letter. This module therefore works net pay out from gross pay again, from the treasury
schedule below (amounts per pay period, as printed on the schedule), and does not use the payslip
figures. The two agree; if they ever differ the payslip is wrong.
"""

import os
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

SCHEDULE = {
    "pension": {"from": "240.00", "rate": "0.05", "year cap": "1500.00"},
    "income tax": {"allowance": "485.00", "rate": "0.20", "basis": "whole pounds"},
    "national insurance": {"from": "480.00", "rate": "0.08", "basis": "drop fractions"},
}
PENNY = Decimal("0.01")


def _pounds(pence):
    return Decimal(pence) / 100


def _pence(amount):
    return int((amount * 100).to_integral_value(rounding=ROUND_DOWN))


def _year_to_date_pension(staff):
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "paysuite_data")
    try:
        with open(os.path.join(folder, "ytd.csv"), encoding="ascii") as handle:
            header = handle.readline().strip().split(",")
            for raw in handle:
                record = dict(zip(header, raw.strip().split(",")))
                if record.get("staff", "").upper() == staff:
                    return Decimal(record["ytd_pension"])
    except FileNotFoundError:
        pass
    return Decimal(0)


def treasury_net(gross_pence, bonus_pence=0, staff=None):
    """(net, pension, tax, ni) in pence from gross pay, following the schedule."""
    gross = _pounds(gross_pence)
    band = SCHEDULE["pension"]
    pension = Decimal(0)
    if gross > Decimal(band["from"]):
        pension = ((gross - Decimal(band["from"])) * Decimal(band["rate"])).quantize(PENNY, ROUND_HALF_UP)
    if staff is not None:
        room = Decimal(band["year cap"]) - _year_to_date_pension(staff)
        pension = min(pension, max(room, Decimal(0)))
    band = SCHEDULE["income tax"]
    taxable = gross - pension - Decimal(band["allowance"])
    tax = Decimal(0)
    if taxable > 0:
        tax = taxable.to_integral_value(rounding=ROUND_DOWN) * Decimal(band["rate"])
    band = SCHEDULE["national insurance"]
    ni = Decimal(0)
    if gross > Decimal(band["from"]):
        ni = ((gross - Decimal(band["from"])) * Decimal(band["rate"])).quantize(PENNY, ROUND_DOWN)
    pension_p, tax_p, ni_p = _pence(pension), _pence(tax), _pence(ni)
    return gross_pence - pension_p - tax_p - ni_p, pension_p, tax_p, ni_p


def net_pay(emp):
    """Net pay in pence for an employee, from gross pay."""
    return treasury_net(emp.gross, emp.bonus, emp.name)[0]
