"""KPI text dashboards.

Printed on the wall-board PC in the ops office (80 columns, fixed font) and e-mailed as plain text
to the site managers. Each KPI is a row in ``KPI_TABLE``:

    (code, label, function, kind, target, direction)

``function(staff)`` returns an integer; ``kind`` says how to show it ('pct10' is tenths of a
percent, 'pence', 'mins', 'count'); ``direction`` is +1 when bigger is better and -1 when
smaller is. Status is OK / WATCH / OFF against the target with a 10% tolerance band.

Add a KPI by writing the function and adding a row; the dashboards pick up every row of the
table unless a dashboard names its own list.
"""

from paysuite.reporting import budgets, compliance, fmt, selectors

BAR_WIDTH = 20
TOLERANCE_PCT = 10


# --- KPI functions: each takes the staff list and returns an int -------------------------------

def kpi_overtime_share(staff):
    paid = sum(l.paid for _e, l in selectors.iter_lines(staff))
    ot = sum(l.overtime for _e, l in selectors.iter_lines(staff))
    if not paid:
        return 0
    return (ot * 2000 + paid) // (paid * 2)       # tenths of a percent


def kpi_agency_share(staff):
    paid = agency = 0
    for e, l in selectors.iter_lines(staff):
        paid += l.paid
        if e.agency:
            agency += l.paid
    if not paid:
        return 0
    return (agency * 2000 + paid) // (paid * 2)


def kpi_night_share(staff):
    paid = sum(l.paid for _e, l in selectors.iter_lines(staff))
    night = sum(l.night for _e, l in selectors.iter_lines(staff))
    return (night * 2000 + paid) // (paid * 2) if paid else 0


def kpi_cost_per_hour(staff):
    """Average pay-line cost per paid hour in pence."""
    paid = sum(l.paid for _e, l in selectors.iter_lines(staff))
    cost = sum(l.total for _e, l in selectors.iter_lines(staff))
    return selectors.half_up(cost * 60, paid) if paid else 0


def kpi_loaded_cost_per_hour(staff):
    paid = sum(l.paid for _e, l in selectors.iter_lines(staff))
    cost = sum(selectors.employer_cost(e) for e in staff)
    return selectors.half_up(cost * 60, paid) if paid else 0


def kpi_shifts_per_person(staff):
    people = len([e for e in staff if e.lines])
    shifts = sum(len(e.lines) for e in staff)
    return selectors.half_up(shifts * 10, people) if people else 0     # tenths


def kpi_no_break(staff):
    return sum(1 for _e, l in selectors.iter_lines(staff) if l.no_break)


def kpi_seventh_days(staff):
    return sum(1 for _e, l in selectors.iter_lines(staff) if l.seventh)


def kpi_rest_premiums(staff):
    return sum(1 for _e, l in selectors.iter_lines(staff) if l.rest_pay)


def kpi_bonus_earners(staff):
    return sum(1 for e in staff if e.bonus)


def kpi_breaches(staff):
    return sum(1 for b in compliance.check_all(staff) if b.severity == "BREACH")


def kpi_avg_net(staff):
    people = [e for e in staff if e.lines]
    if not people:
        return 0
    return selectors.half_up(sum(e.net for e in people), len(people))


def kpi_callins(staff):
    return sum(1 for _e, l in selectors.iter_lines(staff) if l.callin)


def kpi_holiday_pay_share(staff):
    cost = sum(l.total for _e, l in selectors.iter_lines(staff))
    hol = sum(l.total for _e, l in selectors.iter_lines(staff) if l.holiday)
    return (hol * 2000 + cost) // (cost * 2) if cost else 0


# (code, label, function, kind, target, direction)
KPI_TABLE = [
    ("OTS", "Overtime share of hours", kpi_overtime_share, "pct10", 80, -1),
    ("AGS", "Agency share of hours", kpi_agency_share, "pct10", 150, -1),
    ("NTS", "Night share of hours", kpi_night_share, "pct10", 120, -1),
    ("CPH", "Pay cost per paid hour", kpi_cost_per_hour, "pence", 1650, -1),
    ("LCH", "Loaded cost per paid hour", kpi_loaded_cost_per_hour, "pence", 1850, -1),
    ("SPP", "Shifts per person", kpi_shifts_per_person, "tenths", 80, 1),
    ("NBR", "Shifts with imposed break", kpi_no_break, "count", 0, -1),
    ("SVD", "Seventh-day shifts", kpi_seventh_days, "count", 0, -1),
    ("RST", "Rest premiums paid", kpi_rest_premiums, "count", 0, -1),
    ("ATB", "Attendance bonus earners", kpi_bonus_earners, "count", None, 1),
    ("WTB", "Working time breaches", kpi_breaches, "count", 0, -1),
    ("NET", "Average net pay", kpi_avg_net, "pence", None, 1),
    ("CIN", "Call-in shifts", kpi_callins, "count", None, -1),
    ("HOL", "Holiday pay share of cost", kpi_holiday_pay_share, "pct10", None, -1),
]

KPI_BY_CODE = dict((row[0], row) for row in KPI_TABLE)


def show_value(kind, value):
    if kind == "pct10":
        return "%d.%d%%" % divmod(value, 10)
    if kind == "tenths":
        return "%d.%d" % divmod(value, 10)
    if kind == "pence":
        return fmt.pounds(value)
    if kind == "mins":
        return fmt.hhmm(value)
    return str(value)


def status_of(value, target, direction):
    """'OK', 'WATCH', 'OFF' or '' when there is no target."""
    if target is None:
        return ""
    if direction < 0:
        if value <= target:
            return "OK"
        limit = target + max(1, target * TOLERANCE_PCT // 100)
        return "WATCH" if value <= limit else "OFF"
    if value >= target:
        return "OK"
    limit = target - max(1, target * TOLERANCE_PCT // 100)
    return "WATCH" if value >= limit else "OFF"


def bar(value, target, width=BAR_WIDTH):
    """Bar scaled so the target sits at 3/4 of the width; ' ' when there is no target."""
    if not target:
        return " " * width
    filled = min(width, value * (width * 3 // 4) // target) if target else 0
    marker = width * 3 // 4
    cells = ["#" if i < filled else "." for i in range(width)]
    if marker < width:
        cells[marker] = "|" if cells[marker] == "." else "#"
    return "".join(cells)


def evaluate(staff, codes=None):
    """List of (code, label, value, kind, target, status) for the chosen KPI codes."""
    rows = KPI_TABLE if codes is None else [KPI_BY_CODE[c] for c in codes]
    out = []
    for code, label, fn, kind, target, direction in rows:
        value = fn(staff)
        out.append((code, label, value, kind, target, status_of(value, target, direction)))
    return out


def dashboard(staff, title="PAY KPI BOARD", codes=None):
    """The wall board. List of lines, 78 columns or fewer."""
    lines = [title.center(78), "=" * 78]
    lines.append("%-4s %-28s %10s %10s  %-*s %-5s" % ("", "KPI", "Value", "Target", BAR_WIDTH, "", "Stat"))
    lines.append("-" * 78)
    for code, label, value, kind, target, status in evaluate(staff, codes):
        tgt = show_value(kind, target) if target is not None else "-"
        lines.append("%-4s %-28s %10s %10s  %s %-5s" % (
            code, fmt.clip(label, 28), show_value(kind, value), tgt, bar(value, target), status))
    lines.append("-" * 78)
    counts = {}
    for row in evaluate(staff, codes):
        counts[row[5]] = counts.get(row[5], 0) + 1
    lines.append("OK %d   WATCH %d   OFF %d" % (counts.get("OK", 0), counts.get("WATCH", 0),
                                                counts.get("OFF", 0)))
    return lines


def site_board(staff, site):
    """The board for one site: filter lines to the site and run the same KPIs."""
    from paysuite.core.records import EmployeePay
    kept = []
    for emp in staff:
        mine = [l for l in emp.lines if selectors.line_site(l) == site]
        if mine:
            twin = EmployeePay(emp.name, emp.agency)
            twin.lines = mine
            twin.bonus = emp.bonus
            twin.gross = sum(l.total for l in mine)
            twin.pension, twin.tax, twin.ni = emp.pension, emp.tax, emp.ni
            twin.grade, twin.home_site, twin.main_cc = emp.grade, emp.home_site, emp.main_cc
            kept.append(twin)
    return dashboard(kept, "SITE %s KPI BOARD" % site)


def one_liners(staff):
    """Six-line summary for the e-mail subject area."""
    out = []
    for code in ("OTS", "AGS", "NTS", "CPH", "WTB"):
        _c, label, value, kind, target, status = evaluate(staff, [code])[0]
        out.append("%s %s%s" % (label + ":", show_value(kind, value), " [%s]" % status if status else ""))
    return out


def spark(values, width=None):
    """A tiny sparkline in ASCII for a list of ints (used by the weekly mail)."""
    if not values:
        return ""
    lo, hi = min(values), max(values)
    glyphs = " .:-=+*#"
    if hi == lo:
        return glyphs[3] * len(values)
    out = []
    for v in values:
        idx = (v - lo) * (len(glyphs) - 1) // (hi - lo)
        out.append(glyphs[idx])
    return "".join(out)


def weekly_overtime_spark(staff):
    cube = selectors.Cube(selectors.by_week)
    cube.feed(staff)
    series = []
    for key in cube.keys():
        cell = cube.get(key)
        series.append((cell.overtime * 1000) // cell.paid if cell.paid else 0)
    return spark(series)


# Replaced by dashboard() in 2022. Left because the Leeds PC still has a shortcut to it.
def old_board(staff):
    return "\n".join(dashboard(staff, "KPI")) + "\n"


def target_for(code):
    row = KPI_BY_CODE.get(code)
    return row[4] if row else None


def set_target(code, value):
    """Change a target at run time (the ops office does this for the winter peak)."""
    row = KPI_BY_CODE[code]
    new = (row[0], row[1], row[2], row[3], value, row[5])
    KPI_TABLE[KPI_TABLE.index(row)] = new
    KPI_BY_CODE[code] = new
    _ = budgets.AGENCY_CEILING_PCT  # kept so the import is not flagged as unused by the old linter
