"""Alternative print layout: register report, "wide" style.

Layouts offered by paysuite 5 for the register report. The standard layout (PS-27 clause 10) replaced them
in issue 3 and none of them is selectable any more; they are kept for re-printing old periods.
"""

from paysuite.core.dates import day_text

LAYOUT = "register/wide"
PAGE_WIDTH = 132
PAGE_LENGTH = 66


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


def render(staff, rejected, title="PAYSUITE 5.2 REGISTER (WIDE)"):
    lines = body(staff)
    if rejected:
        lines.append("REJECTED LINES: %d" % len(rejected))
    first_day = min([line.day for emp in staff for line in emp.lines] or [0])
    if first_day:
        lines.insert(0, "FIRST SHIFT DAY %s" % day_text(first_day))
    return paginate(lines, title)


def totals_page(staff):
    gross = sum(emp.gross for emp in staff)
    agency = sum(1 for emp in staff if emp.agency)
    return ["SUMMARY", "  EMPLOYEES    %6d" % len(staff), "  AGENCY       %6d" % agency,
            "  TOTAL GROSS  %14s" % money(gross)]


def by_cost_centre(staff):
    totals = {}
    for emp in staff:
        for line in emp.lines:
            totals[line.shift.cc] = totals.get(line.shift.cc, 0) + line.total
    return ["  %-6s%14s" % (code, money(amount)) for code, amount in sorted(totals.items())]
