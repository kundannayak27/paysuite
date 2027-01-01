"""Where each clause of PS-27 is implemented.

Maintained by hand for the internal audit (last full review: paysuite 5.3, issue 2 -> 3 upgrade).
``tools/helpdesk.py clauses`` prints it. Entries are (clause, title, module, function).
"""

CATALOGUE = [
    ("4.1", "Timesheet file and header", "intake.reader", "load"),
    ("4.2.1", "Field clean-up and case folding", "intake.normalise", "split_fields"),
    ("4.2.4", "Timestamp format", "core.dates", "parse_stamp"),
    ("4.2.6", "Clock changes", "core.dates", "clock_change_adjustment"),
    ("4.3", "Line validation and rejection reasons", "intake.validate", "LineValidator"),
    ("4.3.1", "Order of checks", "intake.validate", "CHECK_ORDER"),
    ("4.4", "Merging punches", "intake.merge", "merge_punches"),
    ("4.5", "Overlapping shifts", "intake.merge", "merge_punches"),
    ("5.1", "Day of a shift", "core.dates", "day_of"),
    ("5.2", "Pay week", "core.dates", "week_commencing"),
    ("5.3", "Pay period", "core.periods", "period_for"),
    ("5.4", "Minimum break", "calc.engine", "paid_minutes"),
    ("6.2", "Daily overtime", "calc.overtime", "OvertimeTracker.daily_part"),
    ("6.3", "Weekly overtime", "calc.overtime", "OvertimeTracker.weekly_part"),
    ("6.4", "Consecutive days", "calc.attendance", "StreakCounter"),
    ("6.5", "Overtime rate", "calc.shiftpay", "overtime_pay"),
    ("6.6", "Trainee period", "calc.engine", "shift_rate"),
    ("6.7", "Overtime exemption", "calc.engine", "EmployeeCalculator.pay_shift"),
    ("7.1", "Night supplement", "premiums.night", "apply"),
    ("7.2", "Early start allowance", "premiums.allowances", "early_start"),
    ("7.3", "Meal allowance", "premiums.allowances", "meal"),
    ("7.4", "Call-in minimum", "premiums.callin", "apply"),
    ("7.5", "Daily rest premium", "calc.rest", "RestTracker"),
    ("7.6", "Attendance bonus", "calc.attendance", "attendance_bonus"),
    ("8.1", "Hourly rate", "calc.engine", "shift_rate"),
    ("8.2", "Rounding of pay elements", "core.rounding", "round_pence"),
    ("8.3", "Public holidays", "calc.holiday", "holiday_pay"),
    ("8.4", "Christmas Day", "calc.holiday", "holiday_pay"),
    ("9.1", "Agency staff", "calc.agency", "is_agency"),
    ("9.2", "Agency overtime", "calc.agency", "overtime_factor"),
    ("9.3", "Agency exclusions", "calc.agency", "gets_rest_premium"),
    ("10.1", "Order of employees", "core.pipeline", "staff_names"),
    ("10.4", "Payroll register", "reports.register", "render"),
    ("10.6", "Payslips", "reports.payslip", "render"),
    ("11.2", "Pension", "calc.deductions", "pension"),
    ("11.3", "Income tax", "calc.deductions", "income_tax"),
    ("11.4", "National Insurance", "calc.deductions", "national_insurance"),
    ("12", "Labour costing", "reports.costing", "render"),
    ("13", "Exceptions report", "reports.exceptions", "render"),
    ("14", "BACS export", "reports.export", "render"),
]


def lookup(clause):
    return [entry for entry in CATALOGUE if entry[0] == clause or entry[0].startswith(clause + ".")]


def modules():
    return sorted(set(entry[2] for entry in CATALOGUE))


def format_catalogue():
    out = []
    for clause, title, module, function in CATALOGUE:
        out.append("%-7s %-40s %s.%s" % (clause, title, module, function))
    return out
