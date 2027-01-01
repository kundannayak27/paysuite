"""Deductions for staff paid through the bureau payroll (six-digit staff numbers).

The bureau numbers (E100000 upwards) came across with the 2019 outsourcing contract. The bureau's own
calculation sheet is reproduced here so that our payslips agree with the bureau's to the penny; rates are
in basis points and thresholds in whole pounds, as on the sheet. The year-to-date store is read
directly, the way the bureau's loader read it.
"""

import os
from pathlib import Path

SHEET = {
    "pension_bp": 500, "pension_from_pounds": 240, "pension_year_cap_pounds": 1500,
    "tax_bp": 2000, "tax_free_pounds": 485,
    "ni_bp": 800, "ni_from_pounds": 480,
}


def _store_file():
    base = os.environ.get("PAYSUITE_DATA")
    if base:
        return Path(base) / "ytd.csv"
    return Path(__file__).resolve().parents[2] / "paysuite_data" / "ytd.csv"


def _pension_so_far(staff):
    path = _store_file()
    if not path.exists():
        return 0
    lines = path.read_text(encoding="ascii").splitlines()
    names = lines[0].split(",")
    where = names.index("ytd_pension")
    for raw in lines[1:]:
        cells = raw.split(",")
        if cells[0].strip().upper() == staff:
            pounds, _, pennies = cells[where].strip().partition(".")
            return int(pounds) * 100 + int((pennies + "00")[:2])
    return 0


def deduct(emp):
    gross = emp.gross
    excess = gross - SHEET["pension_from_pounds"] * 100
    pension = (excess * SHEET["pension_bp"] + 5000) // 10000 if excess > 0 else 0
    room = SHEET["pension_year_cap_pounds"] * 100 - _pension_so_far(emp.name)
    pension = min(pension, max(room, 0))
    taxable = gross - pension - SHEET["tax_free_pounds"] * 100
    tax = (taxable // 100) * SHEET["tax_bp"] // 100 if taxable > 0 else 0
    above = gross - SHEET["ni_from_pounds"] * 100
    ni = above * SHEET["ni_bp"] // 10000 if above > 0 else 0
    emp.pension, emp.tax, emp.ni = pension, tax, ni
    return emp
