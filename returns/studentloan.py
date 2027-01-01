"""Student loan deduction plans.

Plans 1, 2, 4 and 5 and the postgraduate loan.  Annual thresholds in whole pounds by the tax
year in which they took effect (year the tax year ENDS, as in the RTI 'TaxYear' element).  The
period threshold is the annual figure over the number of periods, rounded down to whole pounds
-- that is how the 2013 guidance said to do it and the figures have always agreed with the
employer's own checker.

Only the deduction amount and the plan type go on the submission; the balance is never known
to payroll.
"""

PLAN_RATES = {
    "1": 9,
    "2": 9,
    "4": 9,
    "5": 9,
    "PG": 6,
}

# tax year end -> {plan: annual threshold in pounds}
THRESHOLDS = {
    2014: {"1": 16365, "2": 21000},
    2015: {"1": 16910, "2": 21000},
    2016: {"1": 17335, "2": 21000},
    2017: {"1": 17495, "2": 21000},
    2018: {"1": 17775, "2": 21000, "4": 21000},
    2019: {"1": 18330, "2": 25000, "4": 21000, "PG": 21000},
    2020: {"1": 18935, "2": 25725, "4": 23375, "PG": 21000},
    2021: {"1": 19390, "2": 26575, "4": 24140, "PG": 21000},
    2022: {"1": 19895, "2": 27295, "4": 24725, "PG": 21000},
    2023: {"1": 20195, "2": 27295, "4": 25375, "PG": 21000},
    2024: {"1": 22015, "2": 27295, "4": 27660, "5": 25000, "PG": 21000},
}

FIRST_YEAR = min(THRESHOLDS)
LAST_YEAR = max(THRESHOLDS)

# SL flag letters as the old input files carry them
LEGACY_FLAGS = {"Y": "1", "1": "1", "2": "2", "S": "4", "4": "4", "P": "PG"}


class PlanError(ValueError):
    pass


def plan_from_flag(flag):
    """Map whatever the employee record has in its loan field to a plan code, or None."""
    if flag is None:
        return None
    f = str(flag).strip().upper()
    if f in ("", "N", "0", "NONE"):
        return None
    if f in PLAN_RATES:
        return f
    if f in LEGACY_FLAGS:
        return LEGACY_FLAGS[f]
    raise PlanError("unknown student loan flag %r" % flag)


def threshold_for(plan, tax_year_end):
    """Annual threshold in pence for a plan in a tax year.

    Years before the table starts use the first row; plans that did not exist yet raise PlanError.
    """
    year = min(max(tax_year_end, FIRST_YEAR), LAST_YEAR)
    row = THRESHOLDS[year]
    if plan not in row:
        # a plan that starts later: look forward for the first year it appears, then complain
        for y in sorted(THRESHOLDS):
            if plan in THRESHOLDS[y] and y > year:
                raise PlanError("plan %s not in force in %d" % (plan, tax_year_end))
        raise PlanError("no threshold for plan %s" % plan)
    return row[plan] * 100


def period_threshold(plan, tax_year_end, periods):
    annual = threshold_for(plan, tax_year_end)
    pounds = annual // 100 // periods
    return pounds * 100


def deduction(plan, tax_year_end, periods, period_pay):
    """Deduction in pence for one period: rate over the period threshold, on whole pounds of pay.

    ``period_pay`` is NI-able pay in pence.  The excess is truncated to whole pounds first and the
    result is truncated too, so 9% of 10 pounds is 90p, of 11 pounds 99p.
    """
    if plan is None:
        return 0
    limit = period_threshold(plan, tax_year_end, periods)
    excess = period_pay - limit
    if excess <= 0:
        return 0
    pounds = excess // 100
    return pounds * PLAN_RATES[plan]


def deductions_for(plans, tax_year_end, periods, period_pay):
    """Several plans can apply at once (plan 2 together with PG).  Returns {plan: pence}."""
    out = {}
    for p in plans:
        out[p] = deduction(p, tax_year_end, periods, period_pay)
    return out


def total_deduction(plans, tax_year_end, periods, period_pay):
    return sum(deductions_for(plans, tax_year_end, periods, period_pay).values())


def submission_plan_element(plans):
    """What goes in the FPS: the main plan code and a postgraduate marker.

    Returns (plan_or_None, postgrad_bool).  If an employee somehow has two undergraduate plans
    the lowest number wins; the clerk is asked to look at it (see ``plan_warnings``).
    """
    under = sorted(p for p in plans if p != "PG")
    pg = "PG" in plans
    return (under[0] if under else None, pg)


def plan_warnings(plans):
    under = [p for p in plans if p != "PG"]
    notes = []
    if len(under) > 1:
        notes.append("more than one undergraduate plan: %s" % ",".join(sorted(under)))
    for p in plans:
        if p not in PLAN_RATES:
            notes.append("unknown plan %s" % p)
    return notes


# --- 2013 procedural version, still called from legacy_rti -------------------------------------

def sl_deduct_old(flag, pay_pence, periods):
    """Old single-plan calculation with the 2013 threshold.  Do not use for new code."""
    if flag not in ("Y", "1", "2"):
        return 0
    limit = (16365 // periods) * 100
    if pay_pence <= limit:
        return 0
    return ((pay_pence - limit) // 100) * 9
