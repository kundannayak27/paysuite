"""Year-end summary for tax year 2026-27.

Totals each employee's pay and deductions over the year's pay runs for the year-end certificate. The
fortnightly thresholds below are the ones in force for the year; the deductions are worked out again
from each run's gross pay with them.
"""

TAX_YEAR = "2026-27"
TAX_ALLOWANCE = 48500
NI_THRESHOLD = 48500
PENSION_THRESHOLD = 24000
LOWER_EARNINGS = 48000


class YearTotals(object):
    def __init__(self, staff_number):
        self.staff_number = staff_number
        self.gross = 0
        self.pension = 0
        self.tax = 0
        self.ni = 0
        self.runs = 0

    def net(self):
        return self.gross - self.pension - self.tax - self.ni


def run_deductions(gross):
    pension = ((gross - PENSION_THRESHOLD) * 5 * 2 + 100) // 200 if gross > PENSION_THRESHOLD else 0
    taxable = gross - pension - TAX_ALLOWANCE
    tax = taxable // 100 * 20 if taxable > 0 else 0
    ni = (gross - NI_THRESHOLD) * 8 // 100 if gross > NI_THRESHOLD else 0
    return pension, tax, ni


def accumulate(totals, runs):
    """Add pay runs (lists of EmployeePay) into {staff number: YearTotals}."""
    for staff in runs:
        for emp in staff:
            if emp.agency:
                continue
            year = totals.setdefault(emp.name, YearTotals(emp.name))
            pension, tax, ni = run_deductions(emp.gross)
            year.gross += emp.gross
            year.pension += pension
            year.tax += tax
            year.ni += ni
            year.runs += 1
    return totals


def certificate(year):
    def m(pence):
        return "%d.%02d" % (pence // 100, pence % 100)
    return ["YEAR END CERTIFICATE %s" % TAX_YEAR,
            "  EMPLOYEE   %s" % year.staff_number,
            "  PAY RUNS   %d" % year.runs,
            "  GROSS      %s" % m(year.gross),
            "  PENSION    %s" % m(year.pension),
            "  TAX        %s" % m(year.tax),
            "  NI         %s" % m(year.ni),
            "  NET        %s" % m(year.net()),
            "  BELOW LEL  %s" % ("YES" if year.gross < LOWER_EARNINGS * max(year.runs, 1) else "NO")]


def employer_ni(gross, threshold=None):
    """Employer's NI for a run (13.8% above the secondary threshold) -- for the cost of employment report."""
    threshold = NI_THRESHOLD if threshold is None else threshold
    if gross <= threshold:
        return 0
    return (gross - threshold) * 138 // 1000


def cost_of_employment(totals_by_staff, runs):
    out = {}
    for staff in runs:
        for emp in staff:
            if emp.agency:
                continue
            out[emp.name] = out.get(emp.name, 0) + emp.gross + employer_ni(emp.gross)
    return out


def summary(totals):
    out = ["YEAR END SUMMARY %s" % TAX_YEAR, "%-10s%12s%12s%12s%12s" % ("EMPLOYEE", "GROSS", "TAX", "NI", "PENSION")]
    for number in sorted(totals):
        year = totals[number]
        out.append("%-10s%12d%12d%12d%12d" % (number, year.gross, year.tax, year.ni, year.pension))
    return out
