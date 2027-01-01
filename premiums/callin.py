"""Call-in minimum (PS-27 clause 7.4).

Anybody called in for a shift is paid for at least ``callin_minimum`` minutes. When a shift's paid time
is shorter, the shortfall is paid at the shift's plain hourly rate as a top-up.
"""

from paysuite import settings


def shortfall(paid):
    minimum = settings.SETTINGS.callin_minimum
    if paid < minimum:
        return minimum - paid
    return 0


def apply(line, rate):
    line.callin = shortfall(line.paid)
    if line.callin:
        pennies_x60 = line.callin * rate
        line.callin_pay = (pennies_x60 + pennies_x60 + 60) // (60 + 60)
    else:
        line.callin_pay = 0
    return line
