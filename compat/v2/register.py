"""PS-27 issue 2 implementation (paysuite 5.2): Payroll register (PS-27 clause 10.4).

DEPRECATED -- kept for re-running issue 2 periods (back pay, audit requests). Imported by
``compat.v2`` so that ``paysuite.compat.v2.run_issue2`` keeps working. Do not change: the outputs must
match the archived issue 2 reports.

Originally reports.register.
"""


from paysuite import settings
from paysuite.core import money as fmt_money
from paysuite.core import timefmt
from paysuite.audit import rejections
from paysuite.reports import common, register_fmt
from paysuite.compat.v2 import timecard


def _night_for_display(line):
    """Night time (clause 7.1) of a shift, capped at its paid time, for the NIGHT column."""
    cfg = settings.SETTINGS
    start, end = line.shift.start, line.shift.end
    total = 0
    for day in range(start // 1440 - 1, end // 1440 + 1):
        low = max(start, day * 1440 + cfg.night_start)
        high = min(end, (day + 1) * 1440 + cfg.night_end)
        if high > low:
            total += high - low
    return min(line.paid, total)


def shift_row(line, regular, overtime, night_minutes):
    s = line.shift
    return "  %-10s%s  %s  %-4s%-7s%-6s%7s%7s%7s %10s" % (
        s.shift_id, s.in_text, s.out_text, s.grade, s.site, s.cc,
        register_fmt.hhmm(regular), register_fmt.hhmm(overtime), register_fmt.hhmm(night_minutes),
        register_fmt.amount(line.total))


def employee_block(emp):
    out = ["EMPLOYEE %s%s" % (emp.name, " AGENCY" if register_fmt.agency_marker(emp.name) else "")]
    reg_total = ot_total = night_total = 0
    for line, regular, overtime in timecard.timecard_rows(emp):
        night_minutes = _night_for_display(line)
        out.append(shift_row(line, regular, overtime, night_minutes))
        reg_total += regular
        ot_total += overtime
        night_total += night_minutes
    out.append(common.label_value("REGULAR HOURS", timefmt.hours(reg_total), 18, 12))
    out.append(common.label_value("OVERTIME HOURS", timefmt.hours(ot_total), 18, 12))
    out.append(common.label_value("NIGHT HOURS", timefmt.hours(night_total), 18, 12))
    if emp.bonus:
        out.append(common.label_value("ATTENDANCE BONUS", fmt_money.money(emp.bonus), 18, 12))
    out.append(common.label_value("GROSS PAY", fmt_money.money(emp.gross), 18, 12))
    return out


def rejected_block(rejected):
    if not rejected:
        return []
    out = ["REJECTED"]
    for rej in rejected:
        out.append(rejections.register_entry(rej))
    return out


def render(staff, rejected):
    out = [common.banner("PAYROLL REGISTER")]
    total = 0
    for emp in common.staff_order(staff):
        out.extend(employee_block(emp))
        total += emp.gross
    out.extend(rejected_block(rejected))
    out.append(common.total_line("EMPLOYEES", str(len(staff))))
    out.append(common.total_line("AGENCY STAFF", str(sum(1 for e in staff if register_fmt.agency_marker(e.name)))))
    out.append(common.total_line("TOTAL GROSS", fmt_money.money(total)))
    return out, common.exit_code(rejected)
