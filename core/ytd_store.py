"""Year-to-date store (PS-27 clause 11.6).

Each employee's running totals for the tax year, kept by the year-end process in
``<install>/paysuite_data/ytd.csv`` (one row per staff number):

    staff,ytd_gross,ytd_pension,rest_premiums,holiday_hours
    E10442,18234.55,612.40,7,41.25

``ytd_gross`` and ``ytd_pension`` are pounds with two decimals, ``rest_premiums`` the number of rest
premiums paid so far this tax year and ``holiday_hours`` the untaken holiday balance in hours. The report
modes only read the store; it is written by the year-end tooling. A staff number with no row has nothing
to date. This module is the only reader of the store.
"""

import csv
import os
from decimal import Decimal

from paysuite import settings

_LOADED = {}


def store_path():
    return os.path.join(settings.data_dir(), "ytd.csv")


def rows():
    path = store_path()
    if path not in _LOADED:
        table = {}
        if os.path.exists(path):
            with open(path, newline="", encoding="ascii") as handle:
                for row in csv.DictReader(handle):
                    table[row["staff"].strip().upper()] = row
        _LOADED[path] = table
    return _LOADED[path]


def _pence(text):
    return int(Decimal(text.strip()) * 100)


def pension_to_date(staff):
    """Pension deducted so far this tax year, in pence."""
    row = rows().get(staff)
    return _pence(row["ytd_pension"]) if row else 0


def rest_premiums_to_date(staff):
    """Rest premiums already paid this tax year (a count)."""
    row = rows().get(staff)
    return int(row["rest_premiums"]) if row else 0
