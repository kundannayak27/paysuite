"""Grade TR (trainee) pay on normal days.

Trainees move to the A1 rate once the trainee period is complete; the engine passes the right rate.
"""

from fractions import Fraction


def _pennies(exact):
    return int(exact + Fraction(1, 2))


def trainee_basic(minutes, rate):
    return _pennies(Fraction(minutes * rate, 60))


def trainee_overtime(minutes, rate, agency):
    uplift = Fraction(2, 2) if agency else Fraction(3, 2)
    return _pennies(Fraction(minutes * rate, 60) * uplift)
