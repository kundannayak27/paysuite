"""Labour costing for finance (PS-27 clause 12).

One row per cost centre with the paid hours booked to it, the direct and agency pay, the on-cost and the
total, largest total first; then a TOTAL row; then the number of rejected lines for each reason.

On-cost is employer's on-cost on direct pay plus the agency's fee on agency pay, each rounded to the
penny separately. Amounts are shown in whole pounds (clause 12.4).
"""

from paysuite import settings
from paysuite.core import rounding
from paysuite.reporting import project_costing
from paysuite.reports import common, costing_fmt


class CostLine(object):
    __slots__ = ("code", "minutes", "direct", "agency")

    def __init__(self, code):
        self.code = code
        self.minutes = 0
        self.direct = 0
        self.agency = 0


def collect(staff):
    lines = {}
    for emp in staff:
        for line in emp.lines:
            row = lines.get(line.shift.cc)
            if row is None:
                row = lines[line.shift.cc] = CostLine(line.shift.cc)
            row.minutes += line.paid
            if emp.agency:
                row.agency += line.total
            else:
                row.direct += line.total
        if emp.bonus:
            row = lines.get(emp.main_cc)
            if row is None:
                row = lines[emp.main_cc] = CostLine(emp.main_cc)
            row.direct += emp.bonus
    return lines


def cost_rows(staff):
    cfg = settings.SETTINGS
    rows = []
    for code, line in collect(staff).items():
        if code == project_costing.PROJECT_CENTRE:
            oncost = project_costing.oncost(line.direct, line.agency)
        else:
            oncost = (rounding.round_half_up(line.direct * cfg.oncost_percent, 100)
                      + rounding.round_half_up(line.agency * cfg.agency_fee_percent, 100))
        rows.append((code, line.minutes, line.direct, line.agency, oncost, line.direct + line.agency + oncost))
    rows.sort(key=lambda row: (-row[5], row[0]))
    return rows


def row_text(label, minutes, amounts):
    text = "%-6s" % label + costing_fmt.hours_cell(minutes)
    for amount in amounts:
        text += costing_fmt.amount_cell(amount)
    return text


def render(staff, rejected):
    out = [common.banner("LABOUR COSTING"),
           "%-6s%9s%10s%10s%10s%10s" % ("CC", "HOURS", "DIRECT", "AGENCY", "ONCOST", "TOTAL")]
    rows = cost_rows(staff)
    for row in rows:
        if row[0] == project_costing.PROJECT_CENTRE:
            out.append("%-6s%9s" % (row[0], project_costing.hours_text(row[1]))
                       + "".join("%10s" % project_costing.pounds_text(a) for a in row[2:]))
            continue
        out.append(row_text(row[0], row[1], row[2:]))
    sums = [sum(row[k] for row in rows) for k in range(1, 6)]
    out.append(row_text("TOTAL", sums[0], sums[1:]))
    if rejected:
        counts = {}
        for rej in rejected:
            counts[rej.reason] = counts.get(rej.reason, 0) + 1
        out.append("REJECTED")
        for reason in sorted(counts):
            out.append("  %-18s%4d" % (reason, counts[reason]))
    return out, common.exit_code(rejected)
