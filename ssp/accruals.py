"""Accruing SSP and company sick pay at period end.

Finance wants two numbers for each open claim at the close of a pay period:

    unposted    pay earned up to the period end that is not yet in the ledger (posted to the next run)
    forecast    what the claim could still cost if the employee stays off to the end of entitlement

The forecast is deliberately rough: weekly SSP rate x weeks of entitlement left, plus company pay
for the full and half days left in the scheme band, plus employer on-cost on the statutory part.
It ignores rate changes, rota weeks and the waiting days still to serve.

Employer on-cost is 12% (the suite's standard figure); it is applied to SSP and company sick pay.
"""

from paysuite.ssp import schemes
from paysuite.ssp.dayutil import fmt_day, fmt_uk
from paysuite.ssp.linking import UNITS_PER_WEEK
from paysuite.ssp.pence import div_half_up, mul_div, pounds
from paysuite.ssp.rates import weekly_rate
from paysuite.tables.grades import GRADE_RATES

ONCOST_PERCENT = 12


class AccrualLine(object):
    __slots__ = ("employee", "claim_first", "unposted_ssp", "unposted_company", "forecast_ssp",
                 "forecast_company", "oncost", "note")

    def __init__(self, employee, claim_first):
        self.employee = employee
        self.claim_first = claim_first
        self.unposted_ssp = 0
        self.unposted_company = 0
        self.forecast_ssp = 0
        self.forecast_company = 0
        self.oncost = 0
        self.note = ""

    def unposted_total(self):
        return self.unposted_ssp + self.unposted_company

    def forecast_total(self):
        return self.forecast_ssp + self.forecast_company

    def __repr__(self):
        return "<AccrualLine %s %s %s>" % (self.employee, fmt_day_safe(self.claim_first),
                                           pounds(self.unposted_total()))


def fmt_day_safe(day):
    try:
        return fmt_day(day)
    except (ValueError, OverflowError):
        return "?"


def oncost(pence):
    return mul_div(pence, ONCOST_PERCENT, 100)


def unposted_for(case, ledger, period_end):
    """(ssp, company) earned by period_end less what is already posted for this claim."""
    earned_ssp = 0
    for monday, days, pence in case.weekly():
        if monday <= period_end:
            earned_ssp += pence
    earned_co = 0
    for monday, pence in schemes.weekly_company_totals(case.company_days):
        if monday <= period_end:
            earned_co += pence
    posted_ssp = posted_co = 0
    for e in ledger.by_employee(case.employee):
        if e.claim_first == case.first_day:
            posted_ssp += e.ssp
            posted_co += e.company
    return earned_ssp - posted_ssp, earned_co - posted_co


def forecast_for(case, hire_day):
    """(ssp, company) still to come if the employee stays off for good.  Zero for ended claims."""
    if case.chain is None or case.agency:
        return 0, 0
    if case.end_reason not in ("ONGOING",):
        return 0, 0
    units_left = case.chain.remaining_units()
    weeks_x100 = units_left * 100 // UNITS_PER_WEEK
    ssp = div_half_up(weekly_rate(case.last_day) * weeks_x100, 100)
    company = 0
    ent = schemes.entitlement_for(case.employee, case.grade, hire_day, case.first_day)
    if ent is not None and case.grade in GRADE_RATES:
        full_used = half_used = 0
        for cd in case.company_days:
            if cd.tier == schemes.TIER_FULL:
                full_used += 1
            elif cd.tier == schemes.TIER_HALF:
                half_used += 1
        full_left = max(ent.full - full_used, 0)
        half_left = max(ent.half - half_used, 0)
        week_pay = schemes.normal_week_pay(case.grade)
        day_pay = div_half_up(week_pay, 5)
        ssp_day = div_half_up(weekly_rate(case.last_day), 5)
        company += full_left * max(day_pay - ssp_day, 0)
        company += half_left * max(div_half_up(day_pay, 2) - ssp_day, 0)
    return ssp, company


def accrue(cases, ledger, hires, period_end):
    """AccrualLine for every open or part-posted chain case.  `hires` is the {emp: (hire, leave)} map."""
    lines = []
    for c in cases:
        if c.kind != "CHAIN" or c.agency:
            continue
        line = AccrualLine(c.employee, c.first_day)
        line.unposted_ssp, line.unposted_company = unposted_for(c, ledger, period_end)
        hire = hires.get(c.employee, (None, None))[0]
        line.forecast_ssp, line.forecast_company = forecast_for(c, hire)
        line.oncost = oncost(line.unposted_total())
        if line.unposted_total() < 0:
            line.note = "over-posted"
        elif c.end_reason == "ONGOING":
            line.note = "open"
        lines.append(line)
    lines.sort(key=lambda l: (l.employee, l.claim_first))
    return lines


def total_unposted(lines):
    return sum([l.unposted_total() for l in lines])


def total_forecast(lines):
    return sum([l.forecast_total() for l in lines])


def accrual_report(lines, period_end):
    out = []
    out.append("SSP ACCRUAL AT %s" % fmt_uk(period_end))
    out.append("%-8s %-10s %10s %10s %10s %10s %8s" % ("Emp", "Claim", "Unp SSP", "Unp co", "Fcst SSP",
                                                       "Fcst co", "On-cost"))
    for l in lines:
        out.append("%-8s %-10s %10s %10s %10s %10s %8s %s" % (
            l.employee, fmt_day(l.claim_first), pounds(l.unposted_ssp), pounds(l.unposted_company),
            pounds(l.forecast_ssp), pounds(l.forecast_company), pounds(l.oncost), l.note))
    out.append("Unposted total %s; forecast total %s; on-cost %s" % (
        pounds(total_unposted(lines)), pounds(total_forecast(lines)),
        pounds(oncost(total_unposted(lines)))))
    return out


def journal_lines(lines, period_end, cc_of=None):
    """Debit/credit pairs for finance, one per cost centre.  `cc_of` maps employee -> cost centre."""
    cc_of = cc_of or {}
    by_cc = {}
    for l in lines:
        cc = cc_of.get(l.employee, "0000")
        by_cc[cc] = by_cc.get(cc, 0) + l.unposted_total() + l.oncost
    out = []
    for cc in sorted(by_cc):
        amt = by_cc[cc]
        if amt == 0:
            continue
        out.append("DR %-6s SICK-PAY-EXP   %10s" % (cc, pounds(amt)))
    total = sum(by_cc.values())
    out.append("CR %-6s SICK-PAY-ACCR  %10s" % ("2200", pounds(total)))
    return out

