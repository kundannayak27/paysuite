"""Night-work and working-time compliance summaries.

Not the statutory returns -- these are the internal summaries HR and the health and safety
committee ask for. Limits restated here (issue 3 of the standard):

    night window            22:00 to 06:00
    daily rest              11 hours between shifts (660 min)
    weekly cap (internal)   48 paid hours in a pay week
    consecutive days        seven in a row is the limit; six is a warning
    night worker            anyone with 3 or more night shifts in the period

The checker recomputes the night overlap from the shift times rather than trusting
``PayLine.night``; the two agree except across a clock change, when the terminals' wall-clock
times are an hour out and ours are as recorded. Differences over 60 minutes are listed.
"""

from paysuite.core import dates
from paysuite.reporting import fmt, selectors
from paysuite.reporting.framework import Column, TableReport, TextBlock

NIGHT_START = 22 * 60
NIGHT_END = 6 * 60
REST_MIN = 11 * 60
WEEK_CAP = 48 * 60
STREAK_WARN = 6
STREAK_LIMIT = 7
NIGHT_WORKER_SHIFTS = 3
NIGHT_LONG_SHIFT = 8 * 60       # night shifts over 8h paid are listed

DAY = dates.MINUTES_PER_DAY


def night_overlap(start, end):
    """Minutes of [start, end) inside any 22:00-06:00 window. Stamps are minute stamps."""
    if end <= start:
        return 0
    total = 0
    first_day = start // DAY - 1
    last_day = end // DAY
    for d in range(first_day, last_day + 1):
        w_lo = d * DAY + NIGHT_START
        w_hi = (d + 1) * DAY + NIGHT_END
        lo = max(start, w_lo)
        hi = min(end, w_hi)
        if hi > lo:
            total += hi - lo
    return total


def shift_is_night(line):
    return line.night > 0


class Breach(object):
    __slots__ = ("kind", "name", "day", "detail", "severity")

    def __init__(self, kind, name, day, detail, severity="BREACH"):
        self.kind = kind
        self.name = name
        self.day = day
        self.detail = detail
        self.severity = severity

    def sort_key(self):
        return (self.name, self.day, self.kind)

    def line(self):
        return "%-6s %-8s %-10s %-9s %s" % (self.severity, self.name, dates.day_text(self.day),
                                            self.kind, self.detail)


class WorkingTimeChecker(object):
    """Walks one employee's shifts in time order as a small state machine.

    States: IDLE (no shift yet), RUN (consecutive-day streak in progress). The 'last end' is
    carried so the gap to the next start can be tested against the daily rest.
    """

    def __init__(self, rest_min=REST_MIN, week_cap=WEEK_CAP):
        self.rest_min = rest_min
        self.week_cap = week_cap
        self.breaches = []

    def reset(self):
        self.state = "IDLE"
        self.last_end = None
        self.streak = 0
        self.last_day = None

    def check_employee(self, emp):
        self.reset()
        ordered = sorted(emp.lines, key=lambda l: (l.shift.start, l.shift.shift_id))
        for line in ordered:
            self._step(emp, line)
        self._weekly(emp)
        return self.breaches

    def _step(self, emp, line):
        sh = line.shift
        day = line.day
        if self.state == "IDLE":
            self.state = "RUN"
            self.streak = 1
        else:
            gap = sh.start - self.last_end
            if 0 <= gap < self.rest_min:
                self.breaches.append(Breach("REST", emp.name, day,
                                            "only %s between shifts" % fmt.hhmm(gap)))
            if day == self.last_day + 1:
                self.streak += 1
            elif day > self.last_day + 1:
                self.streak = 1
            # same day twice leaves the streak alone
        if self.streak >= STREAK_LIMIT:
            self.breaches.append(Breach("STREAK", emp.name, day,
                                        "%d consecutive days" % self.streak))
        elif self.streak == STREAK_WARN and day != self.last_day:
            self.breaches.append(Breach("STREAK", emp.name, day, "6 consecutive days", "WARN"))
        self.last_end = max(sh.end, self.last_end or sh.end)
        self.last_day = day

    def _weekly(self, emp):
        for week, mins in sorted(selectors.weekly_minutes(emp).items()):
            if mins > self.week_cap:
                self.breaches.append(Breach("WEEK", emp.name, week,
                                            "%s paid hours in week from %s" %
                                            (fmt.hours(mins), dates.day_text(week))))


def check_all(staff):
    out = []
    for emp in sorted(staff, key=lambda e: e.name):
        checker = WorkingTimeChecker()
        out.extend(checker.check_employee(emp))
    out.sort(key=lambda b: b.sort_key())
    return out


class BreachList(TableReport):
    title = "WORKING TIME EXCEPTIONS"
    code = "CP01"

    def define_columns(self):
        return [
            Column("Level", 6),
            Column("Staff", 8),
            Column("Date", 10),
            Column("Kind", 7),
            Column("Detail", 44),
        ]

    def build(self, staff):
        found = check_all(staff)
        for b in found:
            self.add_row(b.severity, b.name, dates.day_text(b.day), b.kind, b.detail)
        if not found:
            self.add_note("No exceptions.")
        else:
            tally = {}
            for b in found:
                tally[b.kind] = tally.get(b.kind, 0) + 1
            self.add_note("Totals: " + ", ".join("%s %d" % kv for kv in sorted(tally.items())))


class NightBySite(TableReport):
    title = "NIGHT WORK BY SITE"
    code = "CP02"

    def define_columns(self):
        return [
            Column("Site", 6),
            Column("Night shifts", 12, "int", total=True),
            Column("Night h", 10, "hours", total=True),
            Column("Of paid %", 9, "pct"),
            Column("Night pay", 12, "money", total=True),
            Column("Night staff", 11, "int"),
        ]

    def build(self, staff):
        cube = selectors.Cube(lambda e, l: (selectors.line_site(l),))
        shifts = {}
        for emp, line in selectors.iter_lines(staff):
            cube.feed_one(emp, line)
            if shift_is_night(line):
                shifts[selectors.line_site(line)] = shifts.get(selectors.line_site(line), 0) + 1
        for key in cube.keys():
            cell = cube.get(key)
            nightly = set()
            for emp in staff:
                if any(selectors.line_site(l) == key[0] and shift_is_night(l) for l in emp.lines):
                    nightly.add(emp.name)
            self.add_row(key[0], shifts.get(key[0], 0), cell.night, (cell.night, cell.paid),
                         cell.night_pay, len(nightly))


def night_workers(staff):
    """Employees with NIGHT_WORKER_SHIFTS or more night shifts: [(name, nights, night minutes)]."""
    out = []
    for emp in staff:
        nights = [l for l in emp.lines if shift_is_night(l)]
        if len(nights) >= NIGHT_WORKER_SHIFTS:
            out.append((emp.name, len(nights), sum(l.night for l in nights)))
    out.sort(key=lambda r: (-r[2], r[0]))
    return out


def night_mismatches(staff, tolerance=60):
    """Lines where our overlap and PayLine.night differ by more than tolerance minutes."""
    out = []
    for emp, line in selectors.iter_lines(staff):
        mine = night_overlap(line.shift.start, line.shift.end)
        if abs(mine - line.night) > tolerance:
            out.append((emp.name, line.shift.shift_id, mine, line.night))
    return out


def long_night_shifts(staff):
    out = []
    for emp, line in selectors.iter_lines(staff):
        if shift_is_night(line) and line.paid > NIGHT_LONG_SHIFT:
            out.append((emp.name, dates.day_text(line.day), line.paid))
    out.sort()
    return out


def night_supplement_cost(staff):
    """Night pay in pence split into (NT grade, other grades). NT carries 35%, others 20%."""
    nt = other = 0
    for _emp, line in selectors.iter_lines(staff):
        if selectors.line_grade(line) == "NT":
            nt += line.night_pay
        else:
            other += line.night_pay
    return nt, other


def streak_histogram(staff):
    """{streak length: number of employees whose longest run was that long}."""
    hist = {}
    for emp in staff:
        days = selectors.distinct_days(emp)
        best = run = 0
        prev = None
        for d in days:
            run = run + 1 if prev is not None and d == prev + 1 else 1
            best = max(best, run)
            prev = d
        hist[best] = hist.get(best, 0) + 1
    return hist


class ComplianceSummary(object):
    def __init__(self, with_detail=True):
        self.with_detail = with_detail

    def render(self, staff):
        found = check_all(staff)
        blk = TextBlock("Compliance summary")
        blk.kv("People checked", str(len(staff)))
        blk.kv("Breaches", str(sum(1 for b in found if b.severity == "BREACH")))
        blk.kv("Warnings", str(sum(1 for b in found if b.severity == "WARN")))
        nw = night_workers(staff)
        blk.kv("Night workers (3+ night shifts)", str(len(nw)))
        nt, other = night_supplement_cost(staff)
        blk.kv("Night supplement, NT grade", fmt.pounds(nt))
        blk.kv("Night supplement, other grades", fmt.pounds(other))
        hist = streak_histogram(staff)
        blk.blank()
        blk.lines.append("Longest run of consecutive days")
        for k in sorted(hist):
            blk.lines.append("  %2d days: %d" % (k, hist[k]))
        out = blk.render()
        if self.with_detail:
            out.append("")
            out.extend(BreachList().run(staff).rstrip("\n").split("\n"))
            out.append("")
            out.extend(NightBySite().run(staff).rstrip("\n").split("\n"))
            odd = night_mismatches(staff)
            if odd:
                out.append("")
                out.append("Night minutes differing from the pay lines by over an hour:")
                for name, sid, mine, theirs in odd[:20]:
                    out.append("  %-8s %-10s recomputed %s, paid %s" %
                               (name, sid, fmt.hhmm(mine), fmt.hhmm(theirs)))
            longs = long_night_shifts(staff)
            if longs:
                out.append("")
                out.append("Night shifts over 8 paid hours: %d" % len(longs))
        return "\n".join(out) + "\n"


def compliance_summary(staff, with_detail=True):
    return ComplianceSummary(with_detail).render(staff)


# --- 2017 helpers, still imported by kpi_text -------------------------------------------------

def count_night_shifts(staff):
    n = 0
    for emp in staff:
        for line in emp.lines:
            if shift_is_night(line):
                n += 1
    return n


def count_rest_gaps(staff):
    return sum(1 for b in check_all(staff) if b.kind == "REST")
