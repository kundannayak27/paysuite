"""Premium pay and gross-to-net bridge for the management pack appendix.

Two things live here because they were asked for in the same meeting:

* ``PremiumMix``   how much of the bill is premium (overtime, night, call-in, rest, allowances)
* ``bridge``       gross to net for the whole list, with a sanity check of each deduction against
                   the rule of thumb it should follow

The sanity checks restate the issue 3 deduction rules in the simplest form that is right to
within a few pounds, so they flag *large* departures only. They are not a recalculation (that
is ``calc.deductions``, which this module never imports) and a flag is a reason to look, not
proof of an error:

    pension  5% of gross over 240.00 for the period (employee)
    tax      20% over 485.00, worked on whole pounds
    NI       8% over 480.00
    bonus    30.00 for ten or more working days
    rest premium  at most 3 per period, 15.00 each
"""

from paysuite.reporting import fmt, selectors
from paysuite.reporting.framework import Column, TableReport, TextBlock

PENSION_FLOOR = 24000
TAX_FLOOR = 48500
NI_FLOOR = 48000
BONUS_AMOUNT = 3000
BONUS_DAYS = 10
REST_PREMIUM = 1500
REST_MAX = 3

# tolerance for the sanity checks, pence
CHECK_TOLERANCE = 500

ELEMENTS = (
    ("basic", "Basic pay"),
    ("extra", "Overtime premium"),
    ("night_pay", "Night supplement"),
    ("allowance", "Allowances"),
    ("callin_pay", "Call-in"),
    ("rest_pay", "Rest premium"),
)


def element_totals(staff, agency=None):
    """{element attr: pence} over the staff, optionally only agency (True) or direct (False)."""
    tot = dict((a, 0) for a, _l in ELEMENTS)
    for emp in staff:
        if agency is not None and bool(emp.agency) != agency:
            continue
        for line in emp.lines:
            tot["basic"] += line.basic
            tot["extra"] += line.extra
            tot["night_pay"] += line.night_pay
            tot["allowance"] += line.allowance
            tot["callin_pay"] += line.callin_pay
            tot["rest_pay"] += line.rest_pay
    return tot


class PremiumMix(TableReport):
    title = "PAY ELEMENTS"
    code = "PA01"

    def define_columns(self):
        return [
            Column("Element", 20),
            Column("Direct", 13, "money", total=True),
            Column("Agency", 13, "money", total=True),
            Column("All", 13, "money", total=True),
            Column("Share %", 8, "pct"),
        ]

    def build(self, staff):
        d = element_totals(staff, False)
        a = element_totals(staff, True)
        grand = sum(d.values()) + sum(a.values())
        for attr, label in ELEMENTS:
            self.add_row(label, d[attr], a[attr], d[attr] + a[attr], (d[attr] + a[attr], grand))
        premiums = grand - d["basic"] - a["basic"]
        self.add_note("Premium share of all pay: %s%%" % fmt.pct(premiums, grand))


def rest_premium_counts(staff):
    """{name: number of lines with a rest premium} for anybody with at least one."""
    out = {}
    for emp in staff:
        n = sum(1 for l in emp.lines if l.rest_pay)
        if n:
            out[emp.name] = n
    return out


def rest_over_cap(staff):
    return sorted(n for n, c in rest_premium_counts(staff).items() if c > REST_MAX)


def working_days(emp):
    return len(selectors.distinct_days(emp))


def bonus_mismatches(staff):
    """Employees whose bonus disagrees with the ten-day rule: [(name, days, bonus, expected)]."""
    out = []
    for emp in staff:
        days = working_days(emp)
        expected = BONUS_AMOUNT if days >= BONUS_DAYS else 0
        if emp.bonus != expected:
            out.append((emp.name, days, emp.bonus, expected))
    return out


def _expected_pension(gross):
    over = gross - PENSION_FLOOR
    return selectors.half_up(over * 5, 100) if over > 0 else 0


def _expected_tax(gross):
    # whole pounds of the taxable amount, so truncate the pence first
    over = (gross - TAX_FLOOR) // 100 * 100
    return selectors.half_up(over * 20, 100) if over > 0 else 0


def _expected_ni(gross):
    over = gross - NI_FLOOR
    return selectors.half_up(over * 8, 100) if over > 0 else 0


def deduction_flags(staff, tolerance=CHECK_TOLERANCE):
    """[(name, what, actual, rough expectation)] for deductions far from the rule of thumb.

    Agency staff are not paid by us and have no deductions here, so they are skipped. The rule
    of thumb takes gross as recorded, which includes the bonus and premiums.
    """
    flags = []
    for emp in staff:
        if emp.agency:
            continue
        for what, actual, expect in (
            ("pension", emp.pension, _expected_pension(emp.gross)),
            ("tax", emp.tax, _expected_tax(emp.gross)),
            ("ni", emp.ni, _expected_ni(emp.gross)),
        ):
            if abs(actual - expect) > tolerance:
                flags.append((emp.name, what, actual, expect))
    return flags


class Bridge(object):
    """Gross to net totals, direct staff only (agency is invoiced, not paid through us)."""

    def __init__(self, staff):
        self.people = [e for e in staff if not e.agency]
        self.gross = sum(e.gross for e in self.people)
        self.bonus = sum(e.bonus for e in self.people)
        self.pension = sum(e.pension for e in self.people)
        self.tax = sum(e.tax for e in self.people)
        self.ni = sum(e.ni for e in self.people)

    @property
    def net(self):
        return self.gross - self.pension - self.tax - self.ni

    def lines(self):
        block = TextBlock("Gross to net (direct staff)")
        block.kv("People", str(len(self.people)))
        block.kv("Gross pay", fmt.pounds(self.gross))
        block.kv("  of which attendance bonus", fmt.pounds(self.bonus))
        block.kv("Pension", fmt.pounds(-self.pension))
        block.kv("Tax", fmt.pounds(-self.tax))
        block.kv("National insurance", fmt.pounds(-self.ni))
        block.kv("Net pay", fmt.pounds(self.net))
        block.kv("Deductions as share of gross", fmt.pct(self.gross - self.net, self.gross) + "%")
        return block.render()


def line_sum_gap(staff):
    """Employees whose gross differs from the sum of their pay lines plus bonus.

    The gap is normally zero; a gap is usually back pay or a manual adjustment that the lines do
    not carry. [(name, gross, lines+bonus)]
    """
    out = []
    for emp in staff:
        total = sum(l.total for l in emp.lines) + emp.bonus
        if total != emp.gross:
            out.append((emp.name, emp.gross, total))
    return out


def premium_report(staff):
    out = PremiumMix().run(staff).rstrip("\n").split("\n")
    out.append("")
    out.extend(Bridge(staff).lines())
    capped = rest_over_cap(staff)
    if capped:
        out.append("")
        out.append("Rest premium over the cap of %d: %s" % (REST_MAX, ", ".join(capped)))
    bad = bonus_mismatches(staff)
    if bad:
        out.append("")
        out.append("Attendance bonus not matching the ten-day rule:")
        for name, days, got, want in bad[:15]:
            out.append("  %-8s %2d days  paid %s  expected %s" % (name, days, fmt.pounds(got), fmt.pounds(want)))
    flags = deduction_flags(staff)
    if flags:
        out.append("")
        out.append("Deductions far from the rule of thumb (%d):" % len(flags))
        for name, what, actual, expect in flags[:15]:
            out.append("  %-8s %-8s paid %10s  rough %10s" % (name, what, fmt.pounds(actual), fmt.pounds(expect)))
    gaps = line_sum_gap(staff)
    if gaps:
        out.append("")
        out.append("Gross not equal to lines plus bonus: %d people" % len(gaps))
    return "\n".join(out) + "\n"
