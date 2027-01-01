"""Year-to-date and holiday balance lines for the payslip.

The payslip shows the year's gross pay so far (including this period) and the holiday balance: the
stored untaken hours plus what this period's paid time accrues at 12.07%. Read from the year-end store
file by column position (staff, ytd gross, ytd pension, rest premiums, holiday hours).
"""

import csv
from fractions import Fraction
from pathlib import Path

ACCRUAL_RATE = Fraction(1207, 10000)
_COLUMNS = {"staff": 0, "gross": 1, "holiday": 4}
_CACHE = {}


def _store():
    path = Path(__file__).resolve().parent.parent.parent / "paysuite_data" / "ytd.csv"
    key = str(path)
    if key not in _CACHE:
        found = {}
        if path.exists():
            with path.open(newline="") as handle:
                reader = csv.reader(handle)
                next(reader, None)
                for cells in reader:
                    if cells:
                        found[cells[_COLUMNS["staff"]].strip().upper()] = cells
        _CACHE[key] = found
    return _CACHE[key]


def _money_pence(text):
    whole, _, frac = text.strip().partition(".")
    return int(whole) * 100 + int(frac.ljust(2, "0")[:2])


def _hours_minutes(text):
    return int(Fraction(text.strip()) * 60)


def gross_to_date(emp):
    cells = _store().get(emp.name)
    earlier = _money_pence(cells[_COLUMNS["gross"]]) if cells else 0
    return earlier + emp.gross


def holiday_balance_minutes(emp):
    cells = _store().get(emp.name)
    stored = _hours_minutes(cells[_COLUMNS["holiday"]]) if cells else 0
    worked = sum(line.paid for line in emp.lines)
    accrued = worked * ACCRUAL_RATE
    return stored + int(accrued + Fraction(1, 2))
