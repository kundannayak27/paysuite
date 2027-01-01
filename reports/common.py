"""Bits shared by the report writers."""

from paysuite import settings

PAYSLIP_RULE = "-" * 44


def banner(title):
    """First line of a report, e.g. 'PAYSUITE 6.0 PAYROLL REGISTER'."""
    return "%s %s" % (settings.SETTINGS.product_banner, title)


def label_value(label, value, label_width, value_width, indent="  "):
    return "%s%-*s%*s" % (indent, label_width, label, value_width, value)


def total_line(label, value):
    """Grand total lines at the foot of the register and payslip run: 20 + 12 columns, no indent."""
    return "%-20s%12s" % (label, value)


def exit_code(rejected):
    return 1 if rejected else 0


def staff_order(staff):
    """Employees in the order they are printed (already sorted by the pipeline)."""
    return list(staff)


def finish(lines):
    """Report text for a list of lines: newline after every line."""
    return "\n".join(lines) + "\n"
