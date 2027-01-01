"""Grade B1 (technician) pay on normal days.

Technician grades were re-banded in issue 2. Overtime multipliers are kept as fractions of the hourly
rate: directly employed technicians get time and a half, agency technicians plain time.
"""

from fractions import Fraction

MULTIPLIER = {"direct": Fraction(3, 2), "agency": Fraction(1)}


def _nearest(value):
    whole, part = divmod(value, 1)
    if part >= Fraction(1, 2):
        whole += 1
    return int(whole)


def pay_regular(minutes, rate):
    return _nearest(Fraction(minutes * rate, 60))


def pay_overtime(minutes, rate, agency):
    kind = "agency" if agency else "direct"
    return _nearest(Fraction(minutes * rate, 60) * MULTIPLIER[kind])
