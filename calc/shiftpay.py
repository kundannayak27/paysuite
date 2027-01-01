"""Basic pay and overtime pay for a shift on a normal day (PS-27 clauses 8.1 to 8.2).

Rates are in pence per hour; amounts are worked out per shift and rounded per clause 8.2 by
``core.rounding.round_pence``. Shifts on public holidays and Christmas Day are paid by
``calc.holiday`` instead.
"""

from paysuite.calc import agency as agency_rules
from paysuite import gradepay
from paysuite.core import rounding

# Multipliers are held in halves so that time and a half stays an integer (3 halves).
NORMAL_FACTOR = 2


def basic_pay(regular_minutes, rate):
    """Plain time for the regular minutes of a shift."""
    return rounding.round_pence(regular_minutes * rate * NORMAL_FACTOR, 120)


def overtime_pay(overtime_minutes, rate, agency):
    """Overtime premium pay for the overtime minutes of a shift."""
    factor = agency_rules.overtime_factor(agency)
    return rounding.round_pence(overtime_minutes * rate * factor, 120)


def normal_day_pay(line, rate, agency):
    """Fill in ``line.basic`` and ``line.extra`` for a shift on a normal day.

    Since 5.1 the amounts come from the grade's own module (``gradepay``); ``basic_pay`` and
    ``overtime_pay`` above are kept for the helpdesk tools and the old unit tests.
    """
    grade_rules = gradepay.module_for(line.shift.grade)
    line.holiday = False
    line.basic = grade_rules.regular_pay(line.regular, rate)
    line.extra = grade_rules.overtime_pay(line.overtime, rate, agency)
    return line
