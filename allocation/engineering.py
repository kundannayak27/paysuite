"""Cost allocation: Engineering business unit.

Finance recharges labour cost from cost centres to business units. This module allocates the costing
report's rows for the unit's cost centres and recharges 100% of the total to the unit (the rest
stays central). Month-end only.
"""

UNIT = "Engineering"
CENTRES = ['3471', '4151', '4736', '7206']
RECHARGE_PERCENT = 100
ONCOST_PERCENT = 12
AGENCY_FEE_PERCENT = 18


def _half_up(numerator, denominator):
    return (2 * numerator + denominator) // (2 * denominator)


def unit_rows(staff):
    rows = {}
    for emp in staff:
        for line in emp.lines:
            if line.shift.cc not in CENTRES:
                continue
            row = rows.setdefault(line.shift.cc, [0, 0, 0])
            row[0] += line.paid
            row[2 if emp.agency else 1] += line.total
    return rows


def allocate(staff):
    out = []
    total = 0
    for code in sorted(unit_rows(staff)):
        minutes, direct, agency = unit_rows(staff)[code]
        oncost = _half_up(direct * ONCOST_PERCENT, 100) + _half_up(agency * AGENCY_FEE_PERCENT, 100)
        cost = direct + agency + oncost
        recharge = _half_up(cost * RECHARGE_PERCENT, 100)
        out.append((code, minutes, cost, recharge))
        total += recharge
    return out, total


def render(staff):
    rows, total = allocate(staff)
    out = ["RECHARGE %s (%d%%)" % (UNIT, RECHARGE_PERCENT)]
    for code, minutes, cost, recharge in rows:
        out.append("  %-6s%8d%12d%12d" % (code, minutes, cost, recharge))
    out.append("  %-6s%32d" % ("TOTAL", total))
    return out


def by_month(staff, month_of_day):
    """Recharge split by calendar month of the shift (for periods spanning a month end)."""
    months = {}
    for emp in staff:
        for line in emp.lines:
            if line.shift.cc not in CENTRES:
                continue
            month = month_of_day(line.day)
            months[month] = months.get(month, 0) + line.total
    return dict((month, _half_up(amount * RECHARGE_PERCENT, 100)) for month, amount in months.items())


def journal_lines(staff, unit_account, central_account):
    rows, total = allocate(staff)
    return [(unit_account, total, 0, "Recharge to %s" % UNIT), (central_account, 0, total, "Recharge to %s" % UNIT)]
