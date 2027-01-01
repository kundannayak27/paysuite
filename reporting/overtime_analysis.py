"""Overtime analysis by site and grade (operations, since 2019).

Three views over the same lines:

* ``OvertimeBySiteGrade``    a table, one row per site/grade with overtime share of paid hours
* ``overtime_matrix``        grade across, sites down, hours only (plain function, 2019 layout)
* ``OvertimeBands``          how many people fell into each weekly overtime band

Overtime here is whatever the pay engine put in ``PayLine.overtime``: daily over 10 h paid,
weekly over 40 h, and every paid minute on a seventh consecutive day. S1 supervisors are exempt
and never show any. Agency overtime is plain time, so its *cost* column is not comparable with
direct staff; the share-of-hours column is.
"""

from paysuite.core import dates
from paysuite.reporting import budgets, fmt, selectors
from paysuite.reporting.framework import Column, TableReport, TextBlock

# weekly overtime bands in minutes: (label, low inclusive, high exclusive)
WEEK_BANDS = (
    ("none", 0, 1),
    ("under 2h", 1, 120),
    ("2h to 5h", 120, 300),
    ("5h to 10h", 300, 600),
    ("10h and over", 600, 10 ** 9),
)

ALERT_SHARE_BP = 1500   # 15% of paid hours is the line operations asked us to flag


class OvertimeBySiteGrade(TableReport):
    title = "OVERTIME BY SITE AND GRADE"
    code = "OA01"

    def __init__(self, include_agency=True, only_site=None, **kw):
        self.include_agency = include_agency
        self.only_site = only_site
        sub = "Agency included" if include_agency else "Direct staff only"
        if only_site:
            sub += ", site %s" % only_site
        TableReport.__init__(self, subtitle=sub, **kw)

    def define_columns(self):
        return [
            Column("Site", 6),
            Column("Grade", 5),
            Column("People", 6, "int"),
            Column("Paid h", 10, "hours", total=True),
            Column("OT h", 9, "hours", total=True),
            Column("OT %", 6, "pct"),
            Column("Plan %", 6, "int"),
            Column("OT cost", 12, "money", total=True),
            Column("Flag", 5),
        ]

    def build(self, staff):
        use = staff if self.include_agency else [e for e in staff if not e.agency]
        cube = selectors.Cube(selectors.by_site_grade)
        for emp, line in selectors.iter_lines(use):
            if self.only_site and selectors.line_site(line) != self.only_site:
                continue
            cube.feed_one(emp, line)
        last_site = None
        for key in cube.keys():
            site, grade = key
            if last_site is not None and site != last_site:
                self.add_subtotal(last_site)
            last_site = site
            cell = cube.get(key)
            plan = budgets.ot_plan_percent(site)
            bp = fmt.ratio_bp(cell.overtime, cell.paid)
            flag = "HIGH" if bp >= ALERT_SHARE_BP else ("OVER" if bp > plan * 100 else "")
            if grade == "S1":
                flag = ""   # exempt grade, nothing to flag
            self.add_row(site, grade, cell.headcount, cell.paid, cell.overtime,
                         (cell.overtime, cell.paid), plan, cell.extra, flag)
        if last_site is not None:
            self.add_subtotal(last_site)


def overtime_matrix(staff, include_agency=True):
    """Hours of overtime, sites down and grades across. Plain text, 2019 layout.

    Returns a list of lines. Empty cells print as '.' so the eye can find the real ones.
    """
    cube = selectors.Cube(selectors.by_site_grade)
    pool = [e for e in staff if include_agency or not e.agency]
    cube.feed(pool)
    site_list = sorted(set(k[0] for k in cube.keys()))
    grade_list = sorted(set(k[1] for k in cube.keys()))
    out = []
    head = "%-6s" % "SITE"
    for g in grade_list:
        head += "%9s" % g
    head += "%10s" % "ALL"
    out.append(head)
    out.append("-" * len(head))
    col_tot = dict((g, 0) for g in grade_list)
    grand = 0
    for s in site_list:
        row = "%-6s" % s
        tot = 0
        for g in grade_list:
            m = cube.get((s, g)).overtime
            row += "%9s" % (fmt.hours(m) if m else ".")
            col_tot[g] += m
            tot += m
        grand += tot
        row += "%10s" % fmt.hours(tot)
        out.append(row)
    out.append("-" * len(head))
    foot = "%-6s" % "ALL"
    for g in grade_list:
        foot += "%9s" % fmt.hours(col_tot[g])
    foot += "%10s" % fmt.hours(grand)
    out.append(foot)
    return out


class OvertimeBands(object):
    """Counts people by their *highest* weekly overtime in the period."""

    def __init__(self, bands=WEEK_BANDS):
        self.bands = bands

    def weekly_overtime(self, emp):
        out = {}
        for line in emp.lines:
            w = selectors.line_week(line)
            out[w] = out.get(w, 0) + line.overtime
        return out

    def band_for(self, minutes):
        for label, lo, hi in self.bands:
            if lo <= minutes < hi:
                return label
        return self.bands[-1][0]

    def tally(self, staff, agency=None):
        counts = dict((b[0], 0) for b in self.bands)
        names = dict((b[0], []) for b in self.bands)
        for emp in staff:
            if agency is not None and emp.agency != agency:
                continue
            weeks = self.weekly_overtime(emp)
            peak = max(weeks.values()) if weeks else 0
            label = self.band_for(peak)
            counts[label] += 1
            names[label].append(emp.name)
        return counts, names

    def render(self, staff):
        block = TextBlock("Weekly overtime bands (highest week per person)")
        for who, flag in (("Direct", False), ("Agency", True)):
            counts, names = self.tally(staff, flag)
            total = sum(counts.values())
            block.lines.append("%s staff: %d" % (who, total))
            for label, _lo, _hi in self.bands:
                n = counts[label]
                block.lines.append("  %-14s %5d  %5s%%" % (label, n, fmt.pct(n, total)))
            top = names[self.bands[-1][0]]
            if top:
                block.lines.append("  top band: %s" % ", ".join(sorted(top)[:8]))
        return block.render()


def weekly_trend(staff):
    """List of (week_commencing_text, paid, overtime, overtime_share_text) in week order."""
    cube = selectors.Cube(selectors.by_week)
    cube.feed(staff)
    rows = []
    for key in cube.keys():
        cell = cube.get(key)
        rows.append((dates.day_text(key[0]), cell.paid, cell.overtime, fmt.pct(cell.overtime, cell.paid)))
    return rows


def trend_lines(staff):
    rows = weekly_trend(staff)
    out = ["%-12s%10s%10s%8s" % ("Week from", "Paid h", "OT h", "OT %")]
    for text, paid, ot, share in rows:
        out.append("%-12s%10s%10s%8s" % (text, fmt.hours(paid), fmt.hours(ot), share))
    if len(rows) >= 2:
        first, last = rows[0], rows[-1]
        out.append("")
        out.append("Overtime share moved from %s%% to %s%% over %d weeks" % (first[3], last[3], len(rows)))
    return out


def daily_vs_weekly(staff):
    """Rough split of overtime into 'long day' overtime and the rest.

    A shift whose paid minutes are over 600 contributes (paid - 600) as daily overtime; anything
    else in ``overtime`` is weekly or seventh-day. Seventh-day lines are counted on their own.
    This does not reproduce the engine exactly (the engine takes weekly overtime from the running
    total) but it is close enough for the operations narrative.
    """
    daily = weekly = seventh = 0
    for _emp, line in selectors.iter_lines(staff):
        if line.overtime <= 0:
            continue
        if line.seventh:
            seventh += line.overtime
            continue
        long_day = max(0, line.paid - 600)
        long_day = min(long_day, line.overtime)
        daily += long_day
        weekly += line.overtime - long_day
    return {"daily": daily, "weekly": weekly, "seventh": seventh}


def top_overtimers(staff, count=10):
    rows = []
    for emp in staff:
        ot = sum(l.overtime for l in emp.lines)
        cost = sum(l.extra for l in emp.lines)
        if ot:
            rows.append((emp.name, emp.grade or "-", ot, cost))
    rows.sort(key=lambda r: (-r[2], r[0]))
    return rows[:count]


class OvertimeAnalysis(object):
    """Everything above in one document."""

    def __init__(self, include_agency=True, leaders=8):
        self.include_agency = include_agency
        self.leaders = leaders

    def render(self, staff):
        lines = ["OVERTIME ANALYSIS", "=" * 40, ""]
        lines.extend(OvertimeBySiteGrade(self.include_agency).run(staff).rstrip("\n").split("\n"))
        lines.append("")
        lines.append("Matrix of overtime hours")
        lines.extend(overtime_matrix(staff, self.include_agency))
        lines.append("")
        lines.extend(OvertimeBands().render(staff))
        lines.append("")
        split = daily_vs_weekly(staff)
        lines.append("Overtime by cause: long days %s h, weekly %s h, seventh day %s h" %
                     (fmt.hours(split["daily"]), fmt.hours(split["weekly"]), fmt.hours(split["seventh"])))
        lines.append("")
        lines.extend(trend_lines(staff))
        rows = top_overtimers(staff, self.leaders)
        if rows:
            lines.append("")
            lines.append("Most overtime hours")
            for name, grade, ot, cost in rows:
                lines.append("  %-8s %-3s %9s h %12s" % (name, grade, fmt.hours(ot), fmt.pounds(cost)))
        return "\n".join(lines) + "\n"


def overtime_analysis(staff, include_agency=True):
    return OvertimeAnalysis(include_agency).render(staff)
