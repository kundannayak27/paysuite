"""Period-close control totals.

At month end finance ticks the payroll journal against a set of control totals: gross pay split by
element, deductions, net pay, agency cost and on-cost. This module produces them from one run so that
the journal can be checked without re-keying the payslips.

It is called by the month-end macro through ``control_totals``; it has no report mode of its own. The
figures must agree with the payslip run, the costing report and the BACS file of the same timesheet:
``cross_check`` lists any control total that does not.
"""

from paysuite import settings
from paysuite.bacs import netpay
from paysuite.core import rounding
from paysuite.core.money import money


class ControlTotals(object):
    FIELDS = ("basic", "overtime", "holiday", "night", "callin", "allowances", "rest", "bonus", "gross",
              "pension", "tax", "ni", "net", "agency_cost", "oncost", "bacs_net")

    def __init__(self):
        for name in self.FIELDS:
            setattr(self, name, 0)

    def as_dict(self):
        return dict((name, getattr(self, name)) for name in self.FIELDS)

    def lines(self):
        out = ["CONTROL TOTALS"]
        for name in self.FIELDS:
            out.append("  %-14s%14s" % (name.upper(), money(getattr(self, name))))
        return out


def control_totals(staff):
    cfg = settings.SETTINGS
    totals = ControlTotals()
    direct_cost = 0
    agency_cost = 0
    for emp in staff:
        if emp.agency:
            agency_cost += sum(line.total for line in emp.lines)
            continue
        for line in emp.lines:
            if line.holiday:
                totals.holiday += line.basic + line.extra
            else:
                totals.basic += line.basic
                totals.overtime += line.extra
            totals.night += line.night_pay
            totals.callin += line.callin_pay
            totals.allowances += line.allowance
            totals.rest += line.rest_pay
        totals.bonus += emp.bonus
        totals.gross += emp.gross
        totals.pension += emp.pension
        totals.tax += emp.tax
        totals.ni += emp.ni
        totals.net += emp.net
        totals.bacs_net += netpay.net_pay(emp)
        direct_cost += emp.gross
    totals.agency_cost = agency_cost
    # on-cost is costed per cost centre on the costing report; the control total is on the run
    # as a whole, so it can differ from the sum of the costing rows by a few pence of rounding
    totals.oncost = (rounding.percent_of(direct_cost, cfg.oncost_percent)
                     + rounding.percent_of(agency_cost, cfg.agency_fee_percent))
    return totals


def cross_check(totals):
    """Names of control totals that do not add up."""
    problems = []
    elements = (totals.basic + totals.overtime + totals.holiday + totals.night + totals.callin
                + totals.allowances + totals.rest + totals.bonus)
    if elements != totals.gross:
        problems.append("gross")
    if totals.gross - totals.pension - totals.tax - totals.ni != totals.net:
        problems.append("net")
    if totals.bacs_net != totals.net:
        problems.append("bacs_net")
    return problems
