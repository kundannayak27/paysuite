"""PS-27 issue 2 implementation (paysuite 5.2): Deductions from gross pay (PS-27 clause 11). Direct staff only. The payslip and the BACS file both use.

DEPRECATED -- kept for re-running issue 2 periods (back pay, audit requests). Imported by
``compat.v2`` so that ``paysuite.compat.v2.run_issue2`` keeps working. Do not change: the outputs must
match the archived issue 2 reports.

Originally calc.deductions.
"""


from paysuite import settings
from paysuite.core import rounding, ytd_store


def pension(gross):
    cfg = settings.SETTINGS
    if gross <= cfg.pension_threshold:
        return 0
    return rounding.percent_of(gross - cfg.pension_threshold, cfg.pension_percent)


def income_tax(gross, pension_amount):
    cfg = settings.SETTINGS
    taxable = gross - pension_amount - cfg.tax_allowance
    if taxable <= 0:
        return 0
    return taxable * cfg.tax_percent // 100


def national_insurance(gross):
    cfg = settings.SETTINGS
    if gross <= cfg.ni_threshold:
        return 0
    return (gross - cfg.ni_threshold) * cfg.ni_percent // 100


def apply(emp):
    """Fill in pension, tax and NI on an EmployeePay.

    Staff with six-digit numbers are paid through the bureau payroll and their deductions are worked out
    by ``paysuite.returns.bureau``. For everyone else pension is capped so that the year's member pension
    does not pass the annual cap (clause 11.2.2), counting what the year-to-date store already holds.
    """
    if len(emp.name) == 7:
        from paysuite.returns import bureau
        return bureau.deduct(emp)
    room = max(0, settings.SETTINGS.pension_annual_cap - ytd_store.pension_to_date(emp.name))
    emp.pension = min(pension(emp.gross), room)
    emp.tax = income_tax(emp.gross, emp.pension)
    emp.ni = national_insurance(emp.gross)
    return emp
