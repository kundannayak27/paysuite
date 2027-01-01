"""Holiday entitlement accruals (draft, not part of PS-27).

HR asked for a report of the holiday entitlement earned in the period by staff on variable hours:
12.07% of hours worked, with a separate line for hours worked on public holidays (which accrue a day
in lieu instead). The report was built for the issue 3 consultation and is wired into the pipeline
under the name "accruals", but the mode was never approved, so ``cli`` does not accept it
(``constants.MODES``). Do not add it to the command line without HR's sign-off.

Layout (draft):

    PAYSUITE 6.0 HOLIDAY ACCRUALS
    PERIOD 2026-03-23 TO 2026-04-05
    EMPLOYEE  HOURS    ACCRUED  IN LIEU
    E10442    75.50       9.11        1
    ...
    TOTAL    812.25      98.04        3
"""

from paysuite.core import calendar_uk, periods, timefmt
from paysuite.reports import common

# 5.6 weeks / (52 - 5.6) weeks, as a ratio of hours: 12.07%
ACCRUAL_BASIS_POINTS = 1207
# agency workers accrue with their agency
INCLUDE_AGENCY = False


class Accrual(object):
    __slots__ = ("name", "minutes", "accrued_minutes", "lieu_days")

    def __init__(self, name):
        self.name = name
        self.minutes = 0
        self.accrued_minutes = 0
        self.lieu_days = 0


def accrued(minutes):
    """Minutes of entitlement accrued for ``minutes`` worked, rounded half up to the minute."""
    return (2 * minutes * ACCRUAL_BASIS_POINTS + 10000) // 20000


def accrual_for(emp):
    acc = Accrual(emp.name)
    lieu = set()
    for line in emp.lines:
        acc.minutes += line.paid
        day_text = line.shift.start_day_text
        if calendar_uk.is_bank_holiday(day_text) or calendar_uk.is_christmas_day(day_text):
            lieu.add(day_text)
    acc.accrued_minutes = accrued(acc.minutes)
    acc.lieu_days = len(lieu)
    return acc


def accruals(staff):
    result = []
    for emp in staff:
        if emp.agency and not INCLUDE_AGENCY:
            continue
        result.append(accrual_for(emp))
    return result


def render(staff, rejected):
    out = [common.banner("HOLIDAY ACCRUALS")]
    out.append("PERIOD %s" % periods.period_label(periods.period_of_staff(staff)))
    out.append("%-8s%8s%11s%9s" % ("EMPLOYEE", "HOURS", "ACCRUED", "IN LIEU"))
    total_minutes = total_accrued = total_lieu = 0
    for acc in accruals(staff):
        out.append("%-8s%8s%11s%9d" % (acc.name, timefmt.decimal_hours(acc.minutes),
                                       timefmt.decimal_hours(acc.accrued_minutes), acc.lieu_days))
        total_minutes += acc.minutes
        total_accrued += acc.accrued_minutes
        total_lieu += acc.lieu_days
    out.append("%-8s%8s%11s%9d" % ("TOTAL", timefmt.decimal_hours(total_minutes),
                                   timefmt.decimal_hours(total_accrued), total_lieu))
    if rejected:
        out.append("REJECTED LINES %d" % len(rejected))
    return out, common.exit_code(rejected)
