"""Headcount and turnover.

Headcount here means *people paid in the period*, not contracts, so a person who left on the
second Friday still counts for the period. FTE is paid hours divided by 80 for a two-week period
(40 a week); it is an indication, agency and part-timers included.

Turnover needs two or more periods. ``PeriodSet`` keeps a labelled list of staff lists, oldest
first, and the functions below compare neighbours:

    joiners   paid in this period, not in the previous one
    leavers   paid in the previous period, not in this one
    stable    paid in both

Because staff numbers are never reused (HR rule), comparing numbers is enough. The E973 block
and the rest of the direct numbers are counted as direct; agency staff are reported separately
and are *not* in the headline turnover figure (they come and go by design).

Records between steps are plain tuples with the index constants below -- this module predates
the use of small classes in the packs and nobody has wanted to touch it.
"""

from paysuite.reporting import budgets, fmt, selectors
from paysuite.reporting.framework import Column, TableReport, TextBlock

# row layout of a headcount record
HC_SITE, HC_GRADE, HC_PEOPLE, HC_MINUTES, HC_AGENCY = range(5)

FTE_MINUTES_PER_PERIOD = 80 * 60


def home_site(emp):
    """Where a person is counted. The pipeline sets ``home_site``; fall back to most hours."""
    if emp.home_site:
        return emp.home_site
    totals = {}
    for line in emp.lines:
        s = selectors.line_site(line)
        totals[s] = totals.get(s, 0) + line.paid
    if not totals:
        return selectors.UNKNOWN
    return sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def main_grade(emp):
    if emp.grade:
        return emp.grade.upper()
    totals = {}
    for line in emp.lines:
        g = selectors.line_grade(line)
        totals[g] = totals.get(g, 0) + line.paid
    if not totals:
        return selectors.UNKNOWN
    return sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def snapshot(staff):
    """List of tuples (site, grade, people, minutes, agency?) -- one per person."""
    out = []
    for emp in staff:
        mins = sum(l.paid for l in emp.lines)
        out.append((home_site(emp), main_grade(emp), 1, mins, bool(emp.agency)))
    return out


def fte(minutes):
    """Whole FTE with one decimal, as text."""
    tenths = selectors.half_up(minutes * 10, FTE_MINUTES_PER_PERIOD)
    return "%d.%d" % divmod(tenths, 10)


def count_by(snap, field, agency=None):
    out = {}
    for rec in snap:
        if agency is not None and rec[HC_AGENCY] != agency:
            continue
        key = rec[field]
        slot = out.setdefault(key, [0, 0])
        slot[0] += rec[HC_PEOPLE]
        slot[1] += rec[HC_MINUTES]
    return out


class HeadcountBySite(TableReport):
    title = "HEADCOUNT BY SITE"
    code = "HC01"

    def __init__(self, budget=None, **kw):
        self.budget = budget or budgets.default_budget()
        TableReport.__init__(self, **kw)

    def define_columns(self):
        return [
            Column("Site", 6),
            Column("Direct", 7, "int", total=True),
            Column("Estab.", 7, "int", total=True),
            Column("Gap", 6, "int", total=True),
            Column("Agency", 7, "int", total=True),
            Column("All", 6, "int", total=True),
            Column("FTE", 8, "text", align="r"),
        ]

    def build(self, staff):
        snap = snapshot(staff)
        direct = count_by(snap, HC_SITE, agency=False)
        agency = count_by(snap, HC_SITE, agency=True)
        for site in sorted(set(direct) | set(agency)):
            d = direct.get(site, [0, 0])
            a = agency.get(site, [0, 0])
            est = self.budget.establishment(site)
            self.add_row(site, d[0], est, d[0] - est, a[0], d[0] + a[0], fte(d[1] + a[1]))
        self.add_note("Gap is direct headcount less establishment; negative means vacancies.")


class HeadcountByGrade(TableReport):
    title = "HEADCOUNT BY GRADE"
    code = "HC02"

    def define_columns(self):
        return [
            Column("Grade", 6),
            Column("Description", 20),
            Column("Direct", 7, "int", total=True),
            Column("Agency", 7, "int", total=True),
            Column("Paid h", 10, "hours", total=True),
        ]

    def build(self, staff):
        from paysuite.tables import grades
        snap = snapshot(staff)
        d = count_by(snap, HC_GRADE, agency=False)
        a = count_by(snap, HC_GRADE, agency=True)
        for g in sorted(set(d) | set(a)):
            dm = d.get(g, [0, 0])
            am = a.get(g, [0, 0])
            self.add_row(g, grades.describe(g), dm[0], am[0], dm[1] + am[1])


class PeriodSet(object):
    """Staff lists for consecutive periods, oldest first."""

    def __init__(self):
        self.labels = []
        self.lists = []

    def add(self, label, staff):
        self.labels.append(label)
        self.lists.append(list(staff))
        return self

    def pairs(self):
        for i in range(1, len(self.lists)):
            yield self.labels[i - 1], self.lists[i - 1], self.labels[i], self.lists[i]

    def __len__(self):
        return len(self.lists)


def names_of(staff, agency=False):
    return set(e.name for e in staff if bool(e.agency) == agency)


def movement(prev, cur, agency=False):
    """(joiners, leavers, stable) as sorted lists of names."""
    a = names_of(prev, agency)
    b = names_of(cur, agency)
    return sorted(b - a), sorted(a - b), sorted(a & b)


def turnover_bp(prev, cur):
    """Leavers as basis points of the opening direct headcount (0 when there was none)."""
    joined, left, stable = movement(prev, cur)
    opening = len(left) + len(stable)
    return fmt.ratio_bp(len(left), opening)


def stability_bp(prev, cur):
    joined, left, stable = movement(prev, cur)
    opening = len(left) + len(stable)
    return fmt.ratio_bp(len(stable), opening)


class TurnoverReport(object):
    def __init__(self, periods, include_names=False):
        self.periods = periods
        self.include_names = include_names

    def render(self):
        out = ["HEADCOUNT AND TURNOVER", "=" * 40]
        if len(self.periods) < 2:
            out.append("Turnover needs at least two periods; %d supplied." % len(self.periods))
            if len(self.periods):
                out.extend(self._single(self.periods.labels[0], self.periods.lists[0]))
            return "\n".join(out) + "\n"
        hdr = "%-14s%8s%8s%8s%8s%9s%9s" % ("Period", "Open", "Join", "Leave", "Close", "Turn %", "Stab %")
        out.append(hdr)
        out.append("-" * len(hdr))
        for _pl, prev, label, cur in self.periods.pairs():
            j, l, s = movement(prev, cur)
            opening = len(l) + len(s)
            out.append("%-14s%8d%8d%8d%8d%9s%9s" % (
                label, opening, len(j), len(l), len(j) + len(s),
                fmt.pct(turnover_bp(prev, cur), 10000), fmt.pct(stability_bp(prev, cur), 10000)))
            if self.include_names and (j or l):
                if j:
                    out.append("    joined: " + " ".join(j[:12]) + (" ..." if len(j) > 12 else ""))
                if l:
                    out.append("    left:   " + " ".join(l[:12]) + (" ..." if len(l) > 12 else ""))
        out.append("")
        out.extend(self._agency_churn())
        return "\n".join(out) + "\n"

    def _single(self, label, staff):
        d, a = len(names_of(staff)), len(names_of(staff, True))
        return ["%s: %d direct, %d agency" % (label, d, a)]

    def _agency_churn(self):
        block = TextBlock("Agency churn (not in headline turnover)")
        for _pl, prev, label, cur in self.periods.pairs():
            j, l, s = movement(prev, cur, agency=True)
            block.lines.append("  %-14s new %3d  gone %3d  kept %3d" % (label, len(j), len(l), len(s)))
        return block.render()


def length_of_service_buckets(periods):
    """How many periods each direct person appears in: {n_periods: count}."""
    seen = {}
    for staff in periods.lists:
        for name in names_of(staff):
            seen[name] = seen.get(name, 0) + 1
    out = {}
    for n in seen.values():
        out[n] = out.get(n, 0) + 1
    return out


def headcount_report(staff, budget=None):
    parts = [HeadcountBySite(budget).run(staff), HeadcountByGrade().run(staff)]
    return "\n".join(parts)


def turnover_report(periods, include_names=False):
    return TurnoverReport(periods, include_names).render()
