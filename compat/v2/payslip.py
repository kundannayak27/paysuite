"""PS-27 issue 2 implementation (paysuite 5.2): Payslips (PS-27 clause 10.6).

DEPRECATED -- kept for re-running issue 2 periods (back pay, audit requests). Imported by
``compat.v2`` so that ``paysuite.compat.v2.run_issue2`` keeps working. Do not change: the outputs must
match the archived issue 2 reports.

Originally reports.payslip.
"""


from paysuite.core import timefmt
from paysuite.core.money import money
from paysuite.absence import payslip_days
from paysuite.accrual import ytd_balance
from paysuite.reports import common, payslip_fmt


def _items(emp):
    """(label, minutes or None, amount) for every payslip item, in print order."""
    holiday_lines = []
    normal_lines = []
    for line in emp.lines:
        if payslip_days.paid_as_holiday(line.shift.start_day_text):
            holiday_lines.append(line)
        else:
            normal_lines.append(line)
    lines = emp.lines
    return [
        ("BASIC PAY", sum(l.regular for l in normal_lines), sum(l.basic for l in normal_lines)),
        ("OVERTIME", sum(l.overtime for l in normal_lines), sum(l.extra for l in normal_lines)),
        ("HOLIDAY PAY", sum(l.paid for l in holiday_lines), sum(l.basic + l.extra for l in holiday_lines)),
        ("NIGHT SUPPLEMENT", sum(l.night for l in lines), sum(l.night_pay for l in lines)),
        ("CALL-IN TOP-UP", sum(l.callin for l in lines), sum(l.callin_pay for l in lines)),
        ("ALLOWANCES", None, sum(l.allowance for l in lines)),
        ("REST PREMIUM", None, sum(l.rest_pay for l in lines)),
        ("ATTENDANCE BONUS", None, emp.bonus),
    ]


def payslip_lines(emp):
    out = [common.PAYSLIP_RULE]
    out.append("PAYSLIP %-8s GRADE %-3s SITE %s" % (emp.name, emp.grade, emp.home_site))
    for label, minutes, amount in _items(emp):
        if not amount:
            continue
        shown = "" if minutes is None else payslip_fmt.hours_2dp(minutes)
        out.append("  %-20s%8s%12s" % (label, shown, payslip_fmt.pounds_and_pence(amount)))
    out.append(common.label_value("GROSS PAY", money(emp.gross), 28, 12))
    out.append(common.label_value("TAX", money(-emp.tax), 28, 12))
    out.append(common.label_value("NI", money(-emp.ni), 28, 12))
    out.append(common.label_value("PENSION", money(-emp.pension), 28, 12))
    out.append(common.label_value("NET PAY", money(emp.net), 28, 12))
    out.append(common.label_value("YTD GROSS", money(ytd_balance.gross_to_date(emp)), 28, 12))
    out.append(common.label_value("HOLIDAY BALANCE", timefmt.decimal_hours(ytd_balance.holiday_balance_minutes(emp)),
                                  28, 12))
    return out


def render(staff, rejected):
    out = [common.banner("PAYSLIPS")]
    out.append(payslip_fmt.period_line(staff))
    direct = [e for e in staff if not e.agency]
    direct.sort(key=lambda e: (-e.net, e.name))
    total = 0
    for emp in direct:
        out.extend(payslip_lines(emp))
        total += emp.net
    out.append(common.PAYSLIP_RULE)
    agency = [e for e in common.staff_order(staff) if e.agency]
    if agency:
        out.append("AGENCY WORKERS")
        for emp in agency:
            out.append("  %-10s%8s" % (emp.name, timefmt.decimal_hours(sum(l.paid for l in emp.lines))))
    if rejected:
        out.append("REJECTED LINES %d" % len(rejected))
    out.append(common.total_line("PAYSLIPS", str(len(direct))))
    out.append(common.total_line("TOTAL NET", money(total)))
    return out, common.exit_code(rejected)
