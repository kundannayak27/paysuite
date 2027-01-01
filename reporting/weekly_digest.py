"""Weekly digest: week-on-week movement for the operations call.

One page. For each pay week in the data it shows hours, cost, overtime and agency share, and the
change from the week before. The digest is built from a list of ``WeekFacts`` -- the generator
``weeks()`` produces them in date order and everything else consumes that stream, so adding a
measure means adding a field in one place.

The 2023 'what moved' paragraph is rule based: it names the biggest mover among the measures that
changed by more than ``MOVE_BP`` (basis points) week on week, and says nothing when none did.
"""

from paysuite.core import dates
from paysuite.reporting import fmt, selectors

MOVE_BP = 500        # 5% week on week counts as movement

MEASURE_LABELS = (
    ("paid", "paid hours"),
    ("cost", "pay cost"),
    ("overtime", "overtime hours"),
    ("agency", "agency hours"),
    ("people", "people paid"),
    ("night", "night hours"),
)


class WeekFacts(object):
    """Totals for one pay week. Plain attributes so the digest can getattr by measure name."""

    def __init__(self, week):
        self.week = week
        self.paid = 0
        self.cost = 0
        self.overtime = 0
        self.agency = 0
        self.night = 0
        self.shifts = 0
        self._people = set()

    @property
    def people(self):
        return len(self._people)

    @property
    def label(self):
        return dates.day_text(self.week)

    def agency_bp(self):
        return fmt.ratio_bp(self.agency, self.paid)

    def overtime_bp(self):
        return fmt.ratio_bp(self.overtime, self.paid)


def weeks(staff):
    """Generator of WeekFacts in week order."""
    table = {}
    for emp, line in selectors.iter_lines(staff):
        w = selectors.line_week(line)
        f = table.get(w)
        if f is None:
            f = table[w] = WeekFacts(w)
        f.paid += line.paid
        f.cost += line.total
        f.overtime += line.overtime
        f.night += line.night
        f.shifts += 1
        f._people.add(emp.name)
        if emp.agency:
            f.agency += line.paid
    for w in sorted(table):
        yield table[w]


def change_bp(prev, cur):
    """Change from prev to cur in basis points of prev; None when prev is zero."""
    if not prev:
        return None
    return selectors.half_up((cur - prev) * 10000, prev)


def movers(prev, cur):
    """[(label, bp)] for measures whose change exceeded MOVE_BP, biggest first."""
    out = []
    for attr, label in MEASURE_LABELS:
        bp = change_bp(getattr(prev, attr), getattr(cur, attr))
        if bp is not None and abs(bp) >= MOVE_BP:
            out.append((label, bp))
    out.sort(key=lambda m: (-abs(m[1]), m[0]))
    return out


def _bp_text(bp):
    if bp is None:
        return "n/a"
    tenths = selectors.half_up(bp, 10)
    sign = "+" if tenths > 0 else ("-" if tenths < 0 else "")
    return "%s%d.%d%%" % (sign, abs(tenths) // 10, abs(tenths) % 10)


def digest_lines(staff):
    facts = list(weeks(staff))
    out = ["WEEKLY DIGEST", "=" * 60]
    if not facts:
        out.append("no pay lines")
        return out
    out.append("%-11s %9s %7s %12s %7s %7s %7s" % (
        "Week from", "Paid h", "chg", "Cost", "chg", "OT %", "Agy %"))
    out.append("-" * 66)
    prev = None
    for f in facts:
        hours_chg = _bp_text(change_bp(prev.paid, f.paid)) if prev else ""
        cost_chg = _bp_text(change_bp(prev.cost, f.cost)) if prev else ""
        out.append("%-11s %9s %7s %12s %7s %7s %7s" % (
            f.label, fmt.hours(f.paid), hours_chg, fmt.pounds(f.cost), cost_chg,
            fmt.pct(f.overtime_bp(), 10000), fmt.pct(f.agency_bp(), 10000)))
        prev = f
    out.append("")
    out.extend(what_moved(facts))
    return out


def what_moved(facts):
    out = []
    for i in range(1, len(facts)):
        m = movers(facts[i - 1], facts[i])
        if not m:
            continue
        label, bp = m[0]
        word = "rose" if bp > 0 else "fell"
        extra = ""
        if len(m) > 1:
            extra = " (also: %s)" % ", ".join(x[0] for x in m[1:3])
        out.append("Week from %s: %s %s %s%s" % (facts[i].label, label, word, _bp_text(abs(bp)), extra))
    if not out:
        out.append("No measure moved by %s or more." % _bp_text(MOVE_BP))
    return out


def busiest_day(staff):
    """(day text, paid minutes) of the day with the most paid minutes, earliest on a tie."""
    per = {}
    for _e, line in selectors.iter_lines(staff):
        per[line.day] = per.get(line.day, 0) + line.paid
    if not per:
        return None
    day = sorted(per, key=lambda d: (-per[d], d))[0]
    return dates.day_text(day), per[day]


def quietest_day(staff):
    per = {}
    for _e, line in selectors.iter_lines(staff):
        per[line.day] = per.get(line.day, 0) + line.paid
    if not per:
        return None
    day = sorted(per, key=lambda d: (per[d], d))[0]
    return dates.day_text(day), per[day]


def day_grid(staff):
    """Matrix: weeks down, Monday..Sunday across, paid hours (one decimal)."""
    grid = {}
    for _e, line in selectors.iter_lines(staff):
        w = selectors.line_week(line)
        row = grid.setdefault(w, [0] * 7)
        row[dates.weekday(line.day)] += line.paid
    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    out = ["%-11s" % "Week from" + "".join("%8s" % n for n in names)]
    for w in sorted(grid):
        out.append("%-11s" % dates.day_text(w) + "".join("%8s" % fmt.hours(m, 1) for m in grid[w]))
    return out


def weekly_digest(staff):
    lines = digest_lines(staff)
    lines.append("")
    lines.extend(day_grid(staff))
    hi = busiest_day(staff)
    lo = quietest_day(staff)
    if hi and lo:
        lines.append("")
        lines.append("Busiest day %s (%s h), quietest %s (%s h)" % (
            hi[0], fmt.hours(hi[1]), lo[0], fmt.hours(lo[1])))
    return "\n".join(lines) + "\n"


def people_by_week(staff):
    """{week text: sorted names} -- used by the rota team to see who was missing."""
    out = {}
    for emp, line in selectors.iter_lines(staff):
        out.setdefault(dates.day_text(selectors.line_week(line)), set()).add(emp.name)
    return dict((k, sorted(v)) for k, v in out.items())


def missing_in_week(staff):
    """Names paid in some week of the data but not in another: {name: [week texts missed]}."""
    by_week = people_by_week(staff)
    everyone = set()
    for names in by_week.values():
        everyone.update(names)
    out = {}
    for wk, names in sorted(by_week.items()):
        have = set(names)
        for n in everyone - have:
            out.setdefault(n, []).append(wk)
    return out


# --- shift patterns (2025, for the rota team) -------------------------------------------------
# When people start, how long they work and how many are on site by the hour. Nothing here
# changes pay; the early-start and meal counts only show how many shifts will draw those
# allowances (early start 04:00-05:30 inclusive, meal when 12 hours have elapsed). The on-site
# profile is a sweep over shift start and end events: a shift that ends exactly on the hour is
# already gone at that hour.

EARLY_FROM = 4 * 60
EARLY_TO = 5 * 60 + 30
MEAL_ELAPSED = 12 * 60

LENGTH_BUCKETS = (
    ("under 4h", 0, 240),
    ("4h to 6h", 240, 360),
    ("6h to 8h", 360, 480),
    ("8h to 10h", 480, 600),
    ("10h to 12h", 600, 720),
    ("12h and over", 720, 10 ** 6),
)


def start_minute(line):
    return line.shift.start % dates.MINUTES_PER_DAY


def is_early(line):
    m = start_minute(line)
    return EARLY_FROM <= m <= EARLY_TO


def is_meal(line):
    return line.shift.elapsed >= MEAL_ELAPSED


def start_histogram(staff):
    """List of 24 counts of shifts starting in each clock hour."""
    hist = [0] * 24
    for _e, line in selectors.iter_lines(staff):
        hist[start_minute(line) // 60] += 1
    return hist


def length_distribution(staff):
    """[(label, count)] by elapsed shift length, in bucket order."""
    counts = [0] * len(LENGTH_BUCKETS)
    for _e, line in selectors.iter_lines(staff):
        el = line.shift.elapsed
        for i, (_label, lo, hi) in enumerate(LENGTH_BUCKETS):
            if lo <= el < hi:
                counts[i] += 1
                break
    return [(LENGTH_BUCKETS[i][0], counts[i]) for i in range(len(counts))]


def histogram_lines(staff, width=40):
    hist = start_histogram(staff)
    top = max(hist) if hist else 0
    out = ["SHIFT START TIMES", "-" * 17]
    for h, n in enumerate(hist):
        if not n:
            continue
        bar = "#" * (n * width // top) if top else ""
        out.append("%02d:00 %6d  %s" % (h, n, bar))
    return out


def events(staff, site=None):
    """Sorted list of (stamp, delta) shift events for the sweep, optionally one site."""
    ev = []
    for _e, line in selectors.iter_lines(staff):
        if site and selectors.line_site(line) != site:
            continue
        ev.append((line.shift.start, 1))
        ev.append((line.shift.end, -1))
    # ends before starts at the same minute
    ev.sort(key=lambda p: (p[0], p[1]))
    return ev


def on_site_profile(staff, site=None):
    """{day ordinal: [24 headcounts at each hour boundary]} from the sweep."""
    ev = events(staff, site)
    if not ev:
        return {}
    first_day = ev[0][0] // dates.MINUTES_PER_DAY
    last_day = ev[-1][0] // dates.MINUTES_PER_DAY
    out = {}
    idx = 0
    on = 0
    for day in range(first_day, last_day + 1):
        row = []
        for hour in range(24):
            t = day * dates.MINUTES_PER_DAY + hour * 60
            while idx < len(ev) and ev[idx][0] <= t:
                on += ev[idx][1]
                idx += 1
            row.append(on)
        out[day] = row
    return out


def peak_on_site(staff, site=None):
    """(day text, hour, headcount) of the highest simultaneous count at an hour boundary."""
    best = None
    for day, row in sorted(on_site_profile(staff, site).items()):
        for hour, n in enumerate(row):
            if best is None or n > best[2]:
                best = (dates.day_text(day), hour, n)
    return best


def allowance_counts(staff):
    early = meal = 0
    for _e, line in selectors.iter_lines(staff):
        if is_early(line):
            early += 1
        if is_meal(line):
            meal += 1
    return early, meal


def handover_gaps(staff, site):
    """Hours of the day (0-23, averaged over days) where on-site count drops under half the peak.

    A crude look for thin cover at shift changes. Returns a sorted list of hours.
    """
    prof = on_site_profile(staff, site)
    if not prof:
        return []
    peak = max(max(r) for r in prof.values())
    if not peak:
        return []
    thin = []
    for hour in range(24):
        total = sum(r[hour] for r in prof.values())
        avg2 = total * 2 // len(prof)
        if avg2 < peak and total:
            thin.append(hour)
    return thin


def pattern_report(staff):
    lines = ["SHIFT PATTERNS", "=" * 40]
    lines.extend(histogram_lines(staff))
    lines.append("")
    lines.append("Shift lengths (elapsed)")
    total = sum(n for _l, n in length_distribution(staff))
    for label, n in length_distribution(staff):
        lines.append("  %-14s %6d %6s%%" % (label, n, fmt.pct(n, total)))
    early, meal = allowance_counts(staff)
    lines.append("")
    lines.append("Early starts: %d   Meal allowance shifts: %d" % (early, meal))
    peak = peak_on_site(staff)
    if peak:
        lines.append("Peak on site (all sites): %d at %02d:00 on %s" % (peak[2], peak[1], peak[0]))
    sites_seen = sorted(set(selectors.line_site(l) for _e, l in selectors.iter_lines(staff)))
    for s in sites_seen:
        p = peak_on_site(staff, s)
        if p:
            lines.append("  %-5s peak %3d  %02d:00 %s" % (s, p[2], p[1], p[0]))
    return "\n".join(lines) + "\n"
