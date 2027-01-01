"""CSV versions of the register and the costing report for the intranet dashboards.

The dashboards were switched off in 2025 and nothing calls these functions any more. They are kept
because finance has asked twice for the dashboard to come back.

Columns follow the printed reports; money is in pence, time in minutes.
"""

from paysuite.reports import costing, timecard


def _csv(values):
    out = []
    for value in values:
        text = str(value)
        if "," in text or '"' in text:
            text = '"' + text.replace('"', '""') + '"'
        out.append(text)
    return ",".join(out)


def register_csv(staff):
    out = [_csv(["employee", "agency", "shift_id", "clock_in", "clock_out", "grade", "site", "cost_centre",
                 "paid_min", "regular_min", "overtime_min", "night_min", "total_pence"])]
    for emp in staff:
        for line, regular, overtime in timecard.timecard_rows(emp):
            s = line.shift
            out.append(_csv([emp.name, "Y" if emp.agency else "N", s.shift_id, s.in_text, s.out_text, s.grade,
                             s.site, s.cc, line.paid, regular, overtime, line.night, line.total]))
    return out


def costing_csv(staff):
    out = [_csv(["cost_centre", "minutes", "direct_pence", "agency_pence", "oncost_pence", "total_pence"])]
    for row in costing.cost_rows(staff):
        out.append(_csv(row))
    return out


def deductions_csv(staff):
    out = [_csv(["employee", "gross", "pension", "tax", "ni", "net"])]
    for emp in staff:
        if emp.agency:
            continue
        out.append(_csv([emp.name, emp.gross, emp.pension, emp.tax, emp.ni, emp.net]))
    return out


def write_csv(path, rows):
    with open(path, "w", encoding="latin-1", newline="") as handle:
        handle.write("\n".join(rows) + "\n")
