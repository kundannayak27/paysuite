"""paysuite 5.2 / PS-27 issue 2 code path (deprecated)."""

ISSUE = 2
BANNER = "PAYSUITE 5.2"


def run_issue2(mode, lines):
    """Run an issue 2 report on a timesheet already read (header first)."""
    from paysuite import settings
    from paysuite.compat.v2 import engine, exceptions, merge, payslip, register, validate
    settings.use_profile("PS27-2")
    try:
        by_employee, rejected = validate.validate(lines)
        staff = []
        for name in sorted(by_employee):
            staff.append(engine.pay_employee(name, merge.merge_punches(by_employee[name], rejected)))
        rejected.sort()
        render = {"register": register.render, "payslip": payslip.render, "exceptions": exceptions.render}[mode]
        return render(staff, rejected)
    finally:
        settings.use_profile()
