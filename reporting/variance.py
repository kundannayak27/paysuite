"""Labour cost variance against budget.

Variance sign convention (finance, not ours): *positive means overspend*, so ``actual - budget``
and 'ADV' (adverse) when positive, 'FAV' when negative. Everything in this module follows that;
the old ``mgmt_pack`` Var column does too.

Budget comes from ``budgets.Budget``. Months with no budget line fall back to the flat site
figures, which are certainly wrong for peak months -- the report says so in a note when it has
had to fall back.

The driver split is the usual two-way one:

    volume effect = (actual hours - budget hours) * budget rate
    rate effect   = (actual rate - budget rate) * actual hours

where 'budget hours' only exists when finance's v2 file carried an hours column; otherwise the
split is omitted rather than invented.
"""

from paysuite.reporting import budgets, fmt, selectors
from paysuite.reporting.framework import Column, TableReport, TextBlock

# RAG bands on |variance| as a share of budget, in basis points. (limit_bp, label)
RAG_BANDS = ((200, "GREEN"), (500, "AMBER"), (10 ** 9, "RED"))

# A site-month with less than this much budget is too small for a percentage to mean anything.
MIN_BUDGET_FOR_RAG = 100000    # 1,000.00


def classify(variance, budget):
    """('ADV'|'FAV'|'ON', rag) for a variance and the budget it is against."""
    if variance == 0:
        side = "ON"
    else:
        side = "ADV" if variance > 0 else "FAV"
    if budget < MIN_BUDGET_FOR_RAG:
        return side, "n/a"
    bp = abs(variance) * 10000 // budget
    for limit, label in RAG_BANDS:
        if bp < limit:
            return side, label
    return side, RAG_BANDS[-1][1]


class VarianceRow(object):
    __slots__ = ("key", "actual", "budget", "hours", "side", "rag")

    def __init__(self, key, actual, budget, hours):
        self.key = key
        self.actual = actual
        self.budget = budget
        self.hours = hours
        self.side, self.rag = classify(actual - budget, budget)

    @property
    def variance(self):
        return self.actual - self.budget

    def share_text(self):
        if self.budget <= 0:
            return "n/a"
        # one decimal, half up, signed
        tenths = selectors.half_up(self.variance * 1000, self.budget)
        sign = "-" if tenths < 0 else ""
        return "%s%d.%d" % (sign, abs(tenths) // 10, abs(tenths) % 10)


def site_variances(staff, budget, ym):
    """VarianceRow per site for one month. Sites with budget but no spend are included."""
    cube = selectors.Cube(selectors.by_month_site)
    for emp, line in selectors.in_month(staff, ym):
        cube.feed_one(emp, line)
    seen = set(k[1] for k in cube.keys())
    rows = []
    for site in sorted(seen | set(budget.known_sites())):
        cell = cube.get((ym, site))
        rows.append(VarianceRow(site, cell.total, budget.site(site, ym), cell.paid))
    return rows


def cc_variances(staff, budget, ym):
    """Only cost centres that have a budget line; the rest are reported as unbudgeted."""
    cube = selectors.Cube(selectors.by_month_cc)
    for emp, line in selectors.in_month(staff, ym):
        cube.feed_one(emp, line)
    rows = []
    unbudgeted = 0
    for key in cube.keys():
        code = key[1]
        cell = cube.get(key)
        bud = budget.cc(code, ym)
        if bud is None:
            unbudgeted += cell.total
            continue
        rows.append(VarianceRow(code, cell.total, bud, cell.paid))
    return rows, unbudgeted


def driver_split(row, budget_hours):
    """(volume, rate) effects in pence, or None when there are no budget hours."""
    if not budget_hours or not row.hours or row.budget <= 0:
        return None
    budget_rate = row.budget * 60 / float(budget_hours * 60)   # pence per hour at budget
    actual_hours = row.hours / 60.0
    volume = int(round((actual_hours - budget_hours) * budget_rate))
    rate = row.variance - volume
    return volume, rate


class LabourVariance(TableReport):
    title = "LABOUR COST VARIANCE"
    code = "LV01"

    def __init__(self, ym, budget=None, **kw):
        self.ym = ym
        self.budget = budget or budgets.default_budget()
        self._used_fallback = False
        TableReport.__init__(self, subtitle="Month: %s   Budget source: %s" %
                             (fmt.month_name(ym), self.budget.source), **kw)

    def define_columns(self):
        return [
            Column("Site", 6),
            Column("Actual", 13, "money", total=True),
            Column("Budget", 13, "money", total=True),
            Column("Variance", 13, "money", total=True),
            Column("Var %", 7, "text", align="r"),
            Column("", 3),
            Column("RAG", 5),
        ]

    def build(self, staff):
        rows = site_variances(staff, self.budget, self.ym)
        for r in rows:
            if (r.key, self.ym) not in self.budget._site and (r.key, "*") not in self.budget._site:
                self._used_fallback = True
            self.add_row(r.key, r.actual, r.budget, r.variance, r.share_text(), r.side, r.rag)
        if self._used_fallback:
            self.add_note("Note: flat fallback budget used for sites with no line in the budget file.")
        reds = [r.key for r in rows if r.rag == "RED"]
        if reds:
            self.add_note("RED: %s" % ", ".join(reds))


def variance_generator(staff, budget, months):
    """Yield (month, VarianceRow) pairs for the given months, sites in order."""
    for ym in months:
        for row in site_variances(staff, budget, ym):
            yield ym, row


def month_totals(staff, budget):
    """List of (month, actual, budget, variance) over all months in the data."""
    out = []
    for ym in selectors.months_present(staff):
        pairs = selectors.in_month(staff, ym)
        cell = selectors.Cell()
        sites = set()
        for emp, line in pairs:
            cell.add(emp, line)
            sites.add(selectors.line_site(line))
        bud = budget.total_for_month(ym, sorted(sites))
        out.append((ym, cell.total, bud, cell.total - bud))
    return out


def cumulative_lines(staff, budget):
    """Running cumulative variance, one line per month."""
    out = ["%-9s%14s%14s%14s%14s" % ("Month", "Actual", "Budget", "Variance", "Cumulative")]
    cum = 0
    for ym, actual, bud, var in month_totals(staff, budget):
        cum += var
        out.append("%-9s%14s%14s%14s%14s" % (fmt.month_name(ym), fmt.pounds(actual), fmt.pounds(bud),
                                             fmt.signed(var), fmt.signed(cum)))
    return out


class DriverReport(object):
    """Volume and rate split by site, only for months where the budget file carried hours."""

    def __init__(self, budget):
        self.budget = budget

    def lines(self, staff, ym):
        block = TextBlock("Variance drivers, %s" % fmt.month_name(ym))
        shown = 0
        for row in site_variances(staff, self.budget, ym):
            bh = self.budget.hours("SITE", row.key, ym)
            split = driver_split(row, bh)
            if split is None:
                continue
            vol, rate = split
            block.lines.append("  %-6s volume %13s   rate %13s   total %13s" %
                               (row.key, fmt.signed(vol), fmt.signed(rate), fmt.signed(row.variance)))
            shown += 1
        if not shown:
            block.lines.append("  no budget hours supplied, split not available")
        return block.render()


def cc_variance_text(staff, budget, ym):
    rows, unbudgeted = cc_variances(staff, budget, ym)
    out = ["COST CENTRE VARIANCE %s" % fmt.month_name(ym)]
    if not rows:
        out.append("  no cost centre budget lines for this month")
    for r in sorted(rows, key=lambda r: (-abs(r.variance), r.key)):
        out.append("  %-5s %-26s %12s %12s %12s %5s" % (
            r.key, fmt.clip(selectors.cc_name(r.key), 26), fmt.pounds(r.actual),
            fmt.pounds(r.budget), fmt.signed(r.variance), r.rag))
    if unbudgeted:
        out.append("  unbudgeted cost centres: %s" % fmt.pounds(unbudgeted))
    return out


def worst_sites(staff, budget, ym, count=3):
    rows = [r for r in site_variances(staff, budget, ym) if r.variance > 0]
    rows.sort(key=lambda r: (-r.variance, r.key))
    return rows[:count]


class VariancePack(object):
    def __init__(self, budget=None, months=None):
        self.budget = budget or budgets.default_budget()
        self.months = months

    def render(self, staff):
        months = self.months or selectors.months_present(staff)
        lines = ["LABOUR COST VARIANCE PACK", "=" * 40]
        for ym in months:
            lines.append("")
            lines.extend(LabourVariance(ym, self.budget).run(staff).rstrip("\n").split("\n"))
            lines.append("")
            lines.extend(cc_variance_text(staff, self.budget, ym))
            lines.append("")
            lines.extend(DriverReport(self.budget).lines(staff, ym))
            worst = worst_sites(staff, self.budget, ym)
            if worst:
                lines.append("")
                lines.append("Largest overspends: " + "; ".join(
                    "%s %s" % (w.key, fmt.signed(w.variance)) for w in worst))
        lines.append("")
        lines.extend(cumulative_lines(staff, self.budget))
        return "\n".join(lines) + "\n"


def variance_report(staff, budget=None, months=None):
    return VariancePack(budget, months).render(staff)
