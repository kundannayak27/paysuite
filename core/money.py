"""Formatting of money amounts for the reports (PS-27 clause 10.2)."""

from paysuite.core import rounding


def grouped(whole):
    """Thousands separated by commas: 1234567 -> '1,234,567'. ``whole`` must be >= 0."""
    digits = str(whole)
    groups = []
    while len(digits) > 3:
        groups.insert(0, digits[-3:])
        digits = digits[:-3]
    groups.insert(0, digits)
    return ",".join(groups)


def money(pence):
    """Pounds and pence with thousands separators, minus sign in front: -1234.5 -> '-1,234.50'."""
    sign = "-" if pence < 0 else ""
    whole, frac = divmod(abs(pence), 100)
    return "%s%s.%02d" % (sign, grouped(whole), frac)


def whole_pounds(pence):
    """Whole pounds as shown on the costing report (clause 12.4)."""
    return rounding.pounds_half_even(pence)


def pounds_text(pence):
    return grouped(whole_pounds(pence))


def bacs_amount(pence, width=11):
    """Zero padded pence for the BACS file."""
    return "%0*d" % (width, pence)
