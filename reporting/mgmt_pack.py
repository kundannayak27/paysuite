"""Monthly management pack.

Produces the pack finance and operations read after each period close: headline figures, cost
by site, cost by cost centre, the direct / agency split, the people with the most premium pay
and a short list of things worth a look. Sections are separate classes so that the regional
managers' version (``RegionalPack``) can reuse them with a filter.

Pack month: the pay period straddles month ends, so lines are bucketed by the month of the
*start day* of the shift. A period that runs 27 Mar - 9 Apr therefore feeds two packs. Finance
know; do not 'fix' it.
"""

from paysuite.core import dates
from paysuite.reporting import budgets, fmt, selectors
from paysuite.reporting.framework import Column, TableReport, TextBlock, stack
from paysuite.tables import sites as site_table

PACK_TITLE = "MONTHLY MANAGEMENT PACK"


class SiteCostTable(TableReport):
    title = "COST BY SITE"
    code = "MP01"

    def __init__(self, ym, budget=None, **kw):
        self.ym = ym
        self.budget = budget or budgets.default_budget()
        TableReport.__init__(self, subtitle="Month: %s" % fmt.month_name(ym), **kw)

    def define_columns(self):
        return [
            Column("Site", 6),
            Column("Name", 24),
            Column("People", 6, "int", total=False),
            Column("Hours", 10, "hours", total=True),
            Column("Basic", 12, "money", total=True),
            Column("Premiums", 12, "money", total=True),
            Column("Gross", 13, "money", total=True),
            Column("Budget", 13, "money", total=True),
            Column("Var", 13, "money", total=True),
        ]

    def build(self, staff):
        cube = selectors.Cube(selectors.by_month_site)
        for emp, line in selectors.in_month(staff, self.ym):
            cube.feed_one(emp, line)
        sites_seen = sorted(set(k[1] for k in cube.keys()))
        region = None
        for site in sites_seen:
            cell = cube.get((self.ym, site))
            reg = selectors.region_of_site(site)
            if reg != region:
                if region is not None:
                    self.add_subtotal(region.title())
                region = reg
            premiums = cell.extra + cell.night_pay + cell.allowance + cell.callin_pay + cell.rest_pay
            bud = self.budget.site(site, self.ym)
            self.add_row(site, site_table.site_name(site), cell.headcount, cell.paid, cell.pay,
                         premiums, cell.total, bud, cell.total - bud)
        if region is not None:
            self.add_subtotal(region.title())


class CostCentreTable(TableReport):
    title = "COST BY COST CENTRE"
    code = "MP02"

    def __init__(self, ym, top=None, **kw):
        self.ym = ym
        self.top = top
        TableReport.__init__(self, subtitle="Month: %s" % fmt.month_name(ym), **kw)

    def define_columns(self):
        return [
            Column("CC", 5),
            Column("Description", 28),
            Column("Family", 18),
            Column("Hours", 10, "hours", total=True),
            Column("Gross", 13, "money", total=True),
            Column("Avg rate", 9, "money"),
        ]

    def build(self, staff):
        cube = selectors.Cube(selectors.by_month_cc)
        for emp, line in selectors.in_month(staff, self.ym):
            cube.feed_one(emp, line)
        rows = []
        for key in cube.keys():
            cell = cube.get(key)
            rows.append((key[1], cell))
        # biggest spend first, code as tie break
        rows.sort(key=lambda r: (-r[1].total, r[0]))
        if self.top:
            rows = rows[: self.top]
        for code, cell in rows:
            avg = selectors.half_up(cell.total * 60, cell.paid) if cell.paid else 0
            self.add_row(code, selectors.cc_name(code), budgets.cc_group(code), cell.paid, cell.total, avg)


class SplitBlock(object):
    """Direct versus agency labour for the month."""

    def __init__(self, ym):
        self.ym = ym

    def lines(self, staff):
        direct = selectors.Cell()
        agency = selectors.Cell()
        for emp, line in selectors.in_month(staff, self.ym):
            (agency if emp.agency else direct).add(emp, line)
        block = TextBlock("Direct and agency labour")
        total_hours = direct.paid + agency.paid
        total_cost = direct.total + agency.total
        block.kv("Direct hours", fmt.hours(direct.paid))
        block.kv("Agency hours", "%s (%s%% of hours)" % (fmt.hours(agency.paid),
                                                          fmt.pct(agency.paid, total_hours)))
        block.kv("Direct pay", fmt.pounds(direct.total))
        block.kv("Agency pay", "%s (%s%% of pay)" % (fmt.pounds(agency.total),
                                                      fmt.pct(agency.total, total_cost)))
        # agency invoice includes the fee; direct carries on-cost. Both estimated from pay lines.
        d_on = selectors.half_up(direct.total * selectors.ONCOST_PCT, 100)
        a_fee = selectors.half_up(agency.total * selectors.AGENCY_FEE_PCT, 100)
        block.kv("Direct on-cost (est.)", fmt.pounds(d_on))
        block.kv("Agency fee (est.)", fmt.pounds(a_fee))
        block.kv("Loaded labour cost", fmt.pounds(total_cost + d_on + a_fee))
        return block.render()


class PremiumLeaders(TableReport):
    """Top earners of premium pay (night, call-in, rest, allowance, overtime extra)."""

    title = "PREMIUM PAY LEADERS"
    code = "MP04"

    def __init__(self, ym, count=10, **kw):
        self.ym = ym
        self.count = count
        TableReport.__init__(self, subtitle="Month: %s, top %d" % (fmt.month_name(ym), count), **kw)

    def define_columns(self):
        return [
            Column("Staff", 8),
            Column("Grade", 5),
            Column("Site", 6),
            Column("Kind", 6),
            Column("Overtime", 12, "money", total=True),
            Column("Night", 12, "money", total=True),
            Column("Call-in", 11, "money", total=True),
            Column("Rest", 10, "money", total=True),
        ]

    def build(self, staff):
        per = {}
        for emp, line in selectors.in_month(staff, self.ym):
            slot = per.setdefault(emp.name, [emp, 0, 0, 0, 0])
            slot[1] += line.extra
            slot[2] += line.night_pay
            slot[3] += line.callin_pay
            slot[4] += line.rest_pay
        ranked = sorted(per.values(), key=lambda s: (-(s[1] + s[2] + s[3] + s[4]), s[0].name))
        for emp, ot, nt, ci, rp in ranked[: self.count]:
            self.add_row(emp.name, emp.grade or "-", emp.home_site or "-",
                         "AGY" if emp.agency else "DIR", ot, nt, ci, rp)


def watch_list(staff, ym):
    """Short text list of things worth a look this month. Thresholds are rules of thumb."""
    out = []
    pairs = selectors.in_month(staff, ym)
    seventh = sum(1 for _e, l in pairs if l.seventh)
    if seventh:
        out.append("%s seventh-day working (paid as all overtime)" % fmt.plural(seventh, "shift"))
    nobreak = sum(1 for _e, l in pairs if l.no_break)
    if nobreak:
        out.append("%s without the minimum break (30 min imposed)" % fmt.plural(nobreak, "shift"))
    rest = sum(1 for _e, l in pairs if l.rest_pay)
    if rest:
        out.append("%s paid a rest premium" % fmt.plural(rest, "shift"))
    # anybody over 60 h in any pay week this month
    heavy = set()
    for emp in staff:
        for week, mins in selectors.weekly_minutes(emp).items():
            if mins > 60 * 60 and dates.day_text(week)[:7] == ym:
                heavy.add(emp.name)
    if heavy:
        out.append("%s over 60 paid hours in a week: %s" % (fmt.plural(len(heavy), "person", "people"),
                                                             ", ".join(sorted(heavy)[:6])))
    if not out:
        out.append("nothing to report")
    return out


class ManagementPack(object):
    """The whole pack for one month. ``render`` returns text."""

    def __init__(self, ym=None, budget=None, top_cc=12, leaders=10):
        self.ym = ym
        self.budget = budget
        self.top_cc = top_cc
        self.leaders = leaders

    def pick_month(self, staff):
        months = selectors.months_present(staff)
        if self.ym:
            return self.ym
        if not months:
            return None
        # busiest month, latest on a tie
        cube = selectors.Cube(lambda e, l: (selectors.line_month(l),))
        cube.feed(staff)
        best = max(cube.keys(), key=lambda k: (cube.get(k).paid, k))
        return best[0]

    def headline(self, staff, ym):
        pairs = selectors.in_month(staff, ym)
        cell = selectors.Cell()
        for emp, line in pairs:
            cell.add(emp, line)
        block = TextBlock("Headlines")
        block.kv("Shifts", str(cell.lines))
        block.kv("People paid", str(cell.headcount))
        block.kv("Paid hours", fmt.hours(cell.paid))
        block.kv("Overtime hours", "%s (%s%%)" % (fmt.hours(cell.overtime), fmt.pct(cell.overtime, cell.paid)))
        block.kv("Night hours", fmt.hours(cell.night))
        block.kv("Pay lines total", fmt.pounds(cell.total))
        budget = self.budget or budgets.default_budget()
        sites = sorted(set(selectors.line_site(l) for _e, l in pairs))
        bud = budget.total_for_month(ym, sites)
        block.kv("Budget (sites worked)", fmt.pounds(bud))
        block.kv("Variance", fmt.signed(cell.total - bud))
        return block.render()

    def render(self, staff):
        ym = self.pick_month(staff)
        if ym is None:
            return fmt.rule(40) + "\n" + PACK_TITLE + "\nno pay lines\n"
        sections = []
        sections.append([PACK_TITLE, "Month: %s" % fmt.month_name(ym), "=" * 40])
        sections.append(self.headline(staff, ym))
        sections.append(SplitBlock(ym).lines(staff))
        sections.append(SiteCostTable(ym, self.budget).run(staff).rstrip("\n").split("\n"))
        sections.append(CostCentreTable(ym, top=self.top_cc).run(staff).rstrip("\n").split("\n"))
        sections.append(PremiumLeaders(ym, self.leaders).run(staff).rstrip("\n").split("\n"))
        notes = TextBlock("Watch list")
        for item in watch_list(staff, ym):
            notes.lines.append("* " + item)
        sections.append(notes.render())
        return "\n".join(stack(sections, spacer=2)) + "\n"


class RegionalPack(ManagementPack):
    """Pack for one region. Lines at other regions' sites are dropped before anything is built."""

    def __init__(self, region, **kw):
        ManagementPack.__init__(self, **kw)
        self.region = region.upper()

    def render(self, staff):
        kept = []
        for emp in staff:
            mine = [l for l in emp.lines
                    if selectors.region_of_site(selectors.line_site(l)) == self.region]
            if not mine:
                continue
            twin = _shallow_copy(emp)
            twin.lines = mine
            # gross is for the whole period; scale is not attempted, the tables use line totals
            kept.append(twin)
        text = ManagementPack.render(self, kept)
        return "REGION: %s\n%s" % (self.region, text)


def _shallow_copy(emp):
    from paysuite.core.records import EmployeePay
    twin = EmployeePay(emp.name, emp.agency)
    twin.lines = list(emp.lines)
    twin.bonus = emp.bonus
    twin.gross = emp.gross
    twin.pension = emp.pension
    twin.tax = emp.tax
    twin.ni = emp.ni
    twin.main_cc = emp.main_cc
    twin.home_site = emp.home_site
    twin.grade = emp.grade
    return twin


def one_page_summary(staff, ym=None):
    """Headline block only, for the e-mail body. Used by the month end checklist."""
    pack = ManagementPack(ym)
    month = pack.pick_month(staff)
    if month is None:
        return "no pay lines\n"
    return "\n".join(pack.headline(staff, month)) + "\n"


# Old name from before the sections were split out; the 2021 checklist still calls it.
def monthly_pack(staff, ym=None, budget=None):
    return ManagementPack(ym, budget).render(staff)
