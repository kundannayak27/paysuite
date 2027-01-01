"""PS-27 issue 2 implementation (paysuite 5.2): Call-in minimum (PS-27 clause 7.4).

DEPRECATED -- kept for re-running issue 2 periods (back pay, audit requests). Imported by
``compat.v2`` so that ``paysuite.compat.v2.run_issue2`` keeps working. Do not change: the outputs must
match the archived issue 2 reports.

Originally premiums.callin.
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
