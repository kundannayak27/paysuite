"""Alternative print layout: payslip report, "laser" style.

Layouts offered by paysuite 5 for the payslip report. The standard layout (PS-27 clause 10) replaced them
in issue 3 and none of them is selectable any more; they are kept for re-printing old periods.
"""

from paysuite.core.dates import day_text

LAYOUT = "payslip/laser"
PAGE_WIDTH = 80
PAGE_LENGTH = 60


def money(pence):
    negative = pence < 0
    pence = abs(pence)
    whole = "{:,}".format(pence // 100)
    return ("-" if negative else "") + whole + ".%02d" % (pence % 100)


def hours(minutes):
    return "%d:%02d" % (minutes // 60, minutes % 60)


def decimal(minutes):
    return "%.2f" % ((minutes * 100 * 2 + 60) // 120 / 100.0)


def paginate(lines, title):
    pages = []
    body = PAGE_LENGTH - 4
    for first in range(0, max(len(lines), 1), body):
        number = len(pages) + 1
        page = [title.center(PAGE_WIDTH), ("PAGE %d" % number).rjust(PAGE_WIDTH), ""]
        page.extend(lines[first:first + body])
        page.append("")
        pages.append(page)
    return pages


def employee_lines(emp):
    out = ["%-10s %s" % (emp.name, "AGENCY" if emp.agency else "")]
    for line in emp.lines:
        s = line.shift
        out.append("  %-10s %s %s %-3s %-6s %8s %8s %12s" % (s.shift_id, s.in_text, s.out_text[11:], s.grade,
                                                             s.site, hours(line.regular), hours(line.overtime),
                                                             money(line.total)))
    out.append("  %-60s %12s" % ("GROSS", money(emp.gross)))
    return out


def body(staff):
    out = []
    for emp in staff:
        out.extend(employee_lines(emp))
        out.append("-" * min(PAGE_WIDTH, 80))
    return out


def render(staff, rejected, title="PAYSUITE 5.2 PAYSLIP (LASER)"):
    lines = body(staff)
    if rejected:
        lines.append("REJECTED LINES: %d" % len(rejected))
    first_day = min([line.day for emp in staff for line in emp.lines] or [0])
    if first_day:
        lines.insert(0, "FIRST SHIFT DAY %s" % day_text(first_day))
    return paginate(lines, title)


def payslip_block(emp):
    lines = ["EMPLOYEE %s   GRADE %s   SITE %s" % (emp.name, emp.grade, emp.home_site), ""]
    basic = sum(l.basic for l in emp.lines if not l.holiday)
    overtime = sum(l.extra for l in emp.lines if not l.holiday)
    holiday = sum(l.basic + l.extra for l in emp.lines if l.holiday)
    for label, amount in (("Basic", basic), ("Overtime", overtime), ("Holiday", holiday),
                          ("Night", sum(l.night_pay for l in emp.lines)),
                          ("Call-in", sum(l.callin_pay for l in emp.lines)),
                          ("Allowances", sum(l.allowance for l in emp.lines)),
                          ("Rest premium", sum(l.rest_pay for l in emp.lines)), ("Bonus", emp.bonus)):
        if amount:
            lines.append("  %-20s%14s" % (label, money(amount)))
    lines.append("  %-20s%14s" % ("Gross", money(emp.gross)))
    for label, amount in (("Tax", emp.tax), ("NI", emp.ni), ("Pension", emp.pension)):
        lines.append("  %-20s%14s" % (label, money(-amount)))
    lines.append("  %-20s%14s" % ("Net", money(emp.net)))
    return lines


def all_payslips(staff):
    return [payslip_block(emp) for emp in staff if not emp.agency]
