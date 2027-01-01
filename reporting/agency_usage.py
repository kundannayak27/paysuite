"""Agency usage and conversion analysis.

Resourcing wants three answers from this module:

1. how much of the labour bill is agency, by site and by week (ceiling is in ``budgets``);
2. what the agency premium costs us compared with the same hours worked by direct staff;
3. which agency workers have been with us long enough to be worth offering a direct contract.

Conventions
-----------
* Agency staff are the ones the pipeline flagged (``EmployeePay.agency``): numbers starting E9
  except the E973 block, which is direct. Do not re-derive it from the number here except in
  ``looks_converted``.
* Agency overtime is plain time, so agency lines have no overtime premium in ``extra``.
* The agency fee is charged on top of gross (18%); a direct employee costs gross plus 12%
  on-cost. The 'premium' is the difference in *rates on the same pay*, nothing more.
"""

from paysuite.core import dates
from paysuite.reporting import budgets, fmt, selectors
from paysuite.reporting.framework import Column, TableReport, TextBlock

# conversion screen
CONVERT_MIN_DAYS = 8             # distinct working days in the period
CONVERT_MIN_PAID = 80 * 60       # paid minutes in the period
CONVERT_WEEKS = 2                # must have worked in both weeks of a two-week period


def looks_converted(name):
    """True for staff numbers in the E973 block, which are direct staff."""
    return name.startswith("E973")


def premium_pence(gross):
    """What an agency worker costs over a direct worker on the same gross, in pence."""
    fee = selectors.half_up(gross * selectors.AGENCY_FEE_PCT, 100)
    oncost = selectors.half_up(gross * selectors.ONCOST_PCT, 100)
    return fee - oncost


class SiteUsage(TableReport):
    title = "AGENCY USAGE BY SITE"
    code = "AG01"

    def define_columns(self):
        return [
            Column("Site", 6),
            Column("Agency", 6, "int"),
            Column("Direct", 6, "int"),
            Column("Agency h", 10, "hours", total=True),
            Column("Direct h", 10, "hours", total=True),
            Column("Agency %", 8, "pct"),
            Column("Agency pay", 13, "money", total=True),
            Column("Fee", 11, "money", total=True),
        ]

    def build(self, staff):
        rows = {}
        for emp, line in selectors.iter_lines(staff):
            site = selectors.line_site(line)
            slot = rows.setdefault(site, {"a": selectors.Cell(), "d": selectors.Cell()})
            slot["a" if emp.agency else "d"].add(emp, line)
        for site in sorted(rows):
            a, d = rows[site]["a"], rows[site]["d"]
            fee = selectors.half_up(a.total * selectors.AGENCY_FEE_PCT, 100)
            self.add_row(site, a.headcount, d.headcount, a.paid, d.paid, (a.paid, a.paid + d.paid),
                         a.total, fee)
        self.add_note("Agency %% is of paid hours. Ceiling on labour cost is %d%% (board paper 2024)." %
                      budgets.AGENCY_CEILING_PCT)


class WeeklyUsage(TableReport):
    title = "AGENCY USAGE BY WEEK"
    code = "AG02"

    def define_columns(self):
        return [
            Column("Week from", 10),
            Column("Agency h", 10, "hours", total=True),
            Column("Total h", 10, "hours", total=True),
            Column("Agency %", 8, "pct"),
            Column("Agency pay", 13, "money", total=True),
            Column("All pay", 13, "money", total=True),
            Column("Of cost %", 9, "pct"),
        ]

    def build(self, staff):
        weeks = {}
        for emp, line in selectors.iter_lines(staff):
            w = selectors.line_week(line)
            slot = weeks.setdefault(w, [0, 0, 0, 0])
            slot[1] += line.paid
            slot[3] += line.total
            if emp.agency:
                slot[0] += line.paid
                slot[2] += line.total
        for w in sorted(weeks):
            ah, th, ap, tp = weeks[w]
            self.add_row(dates.day_text(w), ah, th, (ah, th), ap, tp, (ap, tp))


def ceiling_check(staff):
    """(agency_share_bp_of_cost, ceiling_bp, breached) over the whole list."""
    agency = total = 0
    for emp in staff:
        cost = sum(l.total for l in emp.lines)
        total += cost
        if emp.agency:
            agency += cost
    bp = fmt.ratio_bp(agency, total)
    ceiling = budgets.AGENCY_CEILING_PCT * 100
    return bp, ceiling, bp > ceiling


class Candidate(object):
    __slots__ = ("name", "grade", "site", "days", "paid", "weeks", "gross", "score")

    def __init__(self, emp):
        self.name = emp.name
        self.grade = emp.grade or (emp.lines[0].shift.grade if emp.lines else "-")
        sites = {}
        for l in emp.lines:
            s = selectors.line_site(l)
            sites[s] = sites.get(s, 0) + l.paid
        self.site = sorted(sites.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if sites else "-"
        self.days = len(selectors.distinct_days(emp))
        self.paid = sum(l.paid for l in emp.lines)
        self.weeks = len(set(selectors.line_week(l) for l in emp.lines))
        self.gross = emp.gross
        self.score = self._score()

    def _score(self):
        # crude: days and hours matter equally, a missed week costs a third
        pts = self.days * 10 + self.paid // 60
        if self.weeks < CONVERT_WEEKS:
            pts = pts * 2 // 3
        return pts

    def eligible(self):
        return (self.days >= CONVERT_MIN_DAYS and self.paid >= CONVERT_MIN_PAID
                and self.weeks >= CONVERT_WEEKS)


def conversion_candidates(staff):
    out = []
    for emp in staff:
        if not emp.agency or not emp.lines:
            continue
        cand = Candidate(emp)
        if cand.eligible():
            out.append(cand)
    out.sort(key=lambda c: (-c.score, c.name))
    return out


class ConversionTable(TableReport):
    title = "AGENCY CONVERSION CANDIDATES"
    code = "AG03"

    def define_columns(self):
        return [
            Column("Staff", 8),
            Column("Grade", 5),
            Column("Site", 6),
            Column("Days", 5, "int"),
            Column("Hours", 9, "hours", total=True),
            Column("Gross", 12, "money", total=True),
            Column("Saving", 11, "money", total=True),
            Column("Score", 6, "int"),
        ]

    def build(self, staff):
        for c in conversion_candidates(staff):
            self.add_row(c.name, c.grade, c.site, c.days, c.paid, c.gross, premium_pence(c.gross), c.score)
        self.add_note("Saving is agency fee less direct on-cost on the period's gross; "
                      "it ignores recruitment and training cost.")


def usage_by_grade(staff):
    """{grade: (agency_minutes, total_minutes)}."""
    out = {}
    for emp, line in selectors.iter_lines(staff):
        g = selectors.line_grade(line)
        a, t = out.get(g, (0, 0))
        out[g] = (a + (line.paid if emp.agency else 0), t + line.paid)
    return out


def grade_dependence(staff, threshold_bp=4000):
    """Grades where agency covers more than threshold_bp of hours -- single point of failure."""
    flagged = []
    for g, (a, t) in sorted(usage_by_grade(staff).items()):
        if t and fmt.ratio_bp(a, t) > threshold_bp:
            flagged.append((g, fmt.ratio_bp(a, t)))
    return flagged


def tenure_buckets(staff):
    """Agency workers bucketed by number of weeks seen in the data."""
    buckets = {1: 0, 2: 0}
    for emp in staff:
        if not emp.agency:
            continue
        weeks = len(set(selectors.line_week(l) for l in emp.lines))
        buckets[2 if weeks >= 2 else 1] += 1
    return buckets


class AgencyPack(object):
    def __init__(self, show_candidates=True):
        self.show_candidates = show_candidates

    def summary(self, staff):
        direct, agency = selectors.split_direct_agency(staff)
        block = TextBlock("Agency summary")
        block.kv("Agency people", str(len(agency)))
        block.kv("Direct people", str(len(direct)))
        a_cost = sum(selectors.employer_cost(e) for e in agency)
        d_cost = sum(selectors.employer_cost(e) for e in direct)
        block.kv("Agency invoiced (gross + fee)", fmt.pounds(a_cost))
        block.kv("Direct loaded (gross + on-cost)", fmt.pounds(d_cost))
        bp, ceiling, breached = ceiling_check(staff)
        block.kv("Agency share of pay lines", "%s%% (ceiling %d%%)%s" % (
            fmt.pct(bp, 10000), ceiling // 100, "  ** OVER **" if breached else ""))
        a_gross = sum(e.gross for e in agency)
        block.kv("Premium over direct", fmt.pounds(premium_pence(a_gross)))
        tb = tenure_buckets(staff)
        block.kv("Agency seen in 1 week / 2+ weeks", "%d / %d" % (tb[1], tb[2]))
        for g, bp in grade_dependence(staff):
            block.lines.append("  grade %s is %s%% agency" % (g, fmt.pct(bp, 10000)))
        return block.render()

    def render(self, staff):
        parts = [["AGENCY USAGE AND CONVERSION", "=" * 40], self.summary(staff)]
        for rep in (SiteUsage(), WeeklyUsage()):
            parts.append(rep.run(staff).rstrip("\n").split("\n"))
        if self.show_candidates:
            parts.append(ConversionTable().run(staff).rstrip("\n").split("\n"))
        out = []
        for p in parts:
            out.extend(p)
            out.append("")
        return "\n".join(out)


def agency_pack(staff, show_candidates=True):
    return AgencyPack(show_candidates).render(staff)
