"""From timesheet file to report: read, validate, merge, pay, report."""

from paysuite.calc import engine
from paysuite.compat import v2 as issue2_path  # noqa: F401  (back-pay reruns call issue2_path.run_issue2)
from paysuite.intake import batch_reader, merge, reader, validate
from paysuite.reports import accruals, costing, exceptions, export, payslip, register
from paysuite.util import audit

REPORTS = {
    "register": register.render,
    "payslip": payslip.render,
    "costing": costing.render,
    "exceptions": exceptions.render,
    "export": export.render,
    # draft, not an approved mode: cli refuses it (constants.MODES)
    "accruals": accruals.render,
}

# Finance's outputs are produced from the batch reader (see intake/batch_reader.py).
BATCH_MODES = ("costing", "export")


def accept_lines(mode, lines):
    if mode in BATCH_MODES:
        return batch_reader.read_batch(lines)
    return validate.validate(lines)


def staff_names(by_employee):
    """Employees in report order: by staff number as text (clause 10.1)."""
    return sorted(by_employee)


def build_staff(by_employee, rejected):
    staff = []
    for name in staff_names(by_employee):
        shifts = merge.merge_punches(by_employee[name], rejected)
        staff.append(engine.pay_employee(name, shifts))
    return staff


def produce(mode, lines):
    """(report lines, exit status) for a timesheet already read and header-checked."""
    by_employee, rejected = accept_lines(mode, lines)
    staff = build_staff(by_employee, rejected)
    rejected.sort()
    audit.record("run", mode=mode, employees=len(staff), rejected=len(rejected))
    return REPORTS[mode](staff, rejected)


def run_file(mode, path):
    lines = reader.load(path)
    return produce(mode, lines)
