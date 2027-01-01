"""Rounding helpers (PS-27 clause 8.2 and 12.4).

All money is held as whole pence in Python ints. Never use floats for money in this package: the
reconciliation with finance is to the penny.

This module is the single place where pay amounts are rounded; every pay element in the suite is rounded
through ``round_pence``.
"""


def round_pence(numerator, denominator):
    """Round ``numerator / denominator`` to a whole number of pence.

    Clause 8.2: fractions of a penny are rounded to the nearest penny, an exact half penny upward.
    Both arguments must be non-negative ints.
    """
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    return (2 * numerator + denominator) // (2 * denominator)


def round_half_up(numerator, denominator):
    """Same as ``round_pence``; kept because the costing and pension code call it by this name."""
    return (2 * numerator + denominator) // (2 * denominator)


def truncate_pence(numerator, denominator):
    """Drop any fraction of a penny. Issue 2 used this for every pay element."""
    return numerator // denominator


def percent_of(amount, percent):
    """``percent`` per cent of ``amount`` pence, rounded half up to the penny."""
    return round_half_up(amount * percent, 100)


def pounds_half_even(pence):
    """Whole pounds for a pence amount, an exact 50p to the even pound (clause 12.4)."""
    whole, rest = divmod(pence, 100)
    if rest > 50 or (rest == 50 and whole % 2 == 1):
        whole += 1
    return whole


def ratio_minutes(minutes, rate, factor, divisor):
    """Pay for ``minutes`` at ``rate`` pence per hour scaled by ``factor / divisor``.

    ``divisor`` already includes the 60 minutes in an hour, so the normal call for time and a half
    is ``ratio_minutes(m, rate, 3, 120)``.
    """
    return round_pence(minutes * rate * factor, divisor)
