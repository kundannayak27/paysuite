"""Bradford factor.

    score = S * S * D

where S is the number of separate spells of sickness in the rolling 52 weeks (364 days) ending on the
day of interest and D is the total number of working days lost in those spells. Only SICK requests
that are in an OFF state count.

Spell rules
  * two sickness requests with nothing but non-working days between them are one spell (Friday sick,
    back Monday sick again is ONE spell if the pattern does not work the weekend)
  * a spell that began before the window is counted from the first day inside the window; it still
    counts as a spell
  * half days count 0.5 (held as hundredths, so 50)
  * no pro-rating for part-timers: HR looked at it in 2021 and decided against

Trigger levels are in ``LEVELS``; the first one reached or passed is reported.
"""

from paysuite.absence import abs_types, states
from paysuite.absence.notices import days_text, table
from paysuite.core.dates import day_text

WINDOW_DAYS = 364

# (minimum score, code, what happens)
LEVELS = (
    (0, "NONE", "no action"),
    (51, "L1", "informal conversation with line manager"),
    (201, "L2", "written warning stage review"),
    (401, "L3", "final review meeting with HR"),
    (651, "L4", "HR case review"),
)


class Spell(object):
    """One continuous spell of sickness inside a window. Days are hundredths of a working day."""

    def __init__(self, first, last, days100, requests):
        self.first = first
        self.last = last
        self.days100 = days100
        self.requests = list(requests)

    @property
    def days(self):
        return self.days100 / 100.0

    def __repr__(self):
        return "Spell(%s..%s %s)" % (day_text(self.first), day_text(self.last), days_text(self.days100))


def _sick_requests(ledger, number):
    out = []
    for r in ledger.requests:
        if r.employee == number and r.type_code == abs_types.SICK and r.state in states.OFF_STATES:
            out.append(r)
    return sorted(out, key=lambda r: (r.first, r.last))


def _only_rest_days_between(pattern, a_last, b_first):
    d = a_last + 1
    while d < b_first:
        if pattern.works_on(d):
            return False
        d += 1
    return True


def _days_in_window(req, pattern, lo, hi, region_of):
    """Working-day hundredths of ``req`` that fall in [lo, hi]. Half days only at the ends."""
    from paysuite.absence import bank_holidays
    total = 0
    for d in range(max(req.first, lo), min(req.last, hi) + 1):
        if not pattern.works_on(d) or bank_holidays.is_bank_holiday(d, region_of):
            continue
        part = states.FULL_DAY
        if d == req.first:
            part = req.part_first
        elif d == req.last:
            part = req.part_last
        total += states.DAY_PART_FRACTION[part]
    return total


def spells_for(ledger, number, window_end):
    """Spells of sickness in the 52 weeks up to and including ``window_end``."""
    from paysuite.absence import bank_holidays
    emp = ledger.employee(number)
    region = bank_holidays.region_for_site(emp.site)
    lo = window_end - WINDOW_DAYS + 1
    spells = []
    for req in _sick_requests(ledger, number):
        if req.last < lo or req.first > window_end:
            continue
        days = _days_in_window(req, emp.pattern, lo, window_end, region)
        first = max(req.first, lo)
        last = min(req.last, window_end)
        if spells and _only_rest_days_between(emp.pattern, spells[-1].last, first):
            prev = spells[-1]
            prev.last = last
            prev.days100 += days
            prev.requests.append(req)
        else:
            spells.append(Spell(first, last, days, [req]))
    # a spell made only of rest days or holidays would score nothing and is not a spell
    return [s for s in spells if s.days100 > 0]


def factor(spells):
    """Score for a list of spells. Day total is rounded to the nearest whole day first (half up)."""
    s = len(spells)
    d100 = sum(sp.days100 for sp in spells)
    d = (d100 + 50) // 100
    return s * s * d


def score(ledger, number, on_day):
    return factor(spells_for(ledger, number, on_day))


def level_for(points):
    reached = LEVELS[0]
    for entry in LEVELS:
        if points >= entry[0]:
            reached = entry
    return reached


def level_code(points):
    return level_for(points)[1]


def what_if(ledger, number, on_day, extra_days):
    """Score if the employee were off sick ``extra_days`` more working days as one new spell on ``on_day``."""
    spells = spells_for(ledger, number, on_day)
    spells.append(Spell(on_day, on_day + extra_days - 1, extra_days * 100, []))
    return factor(spells)


def history(ledger, number, first, last, step=7):
    """Generator of (day, score) every ``step`` days -- the graph on the manager page."""
    day = first
    while day <= last:
        yield day, score(ledger, number, day)
        day += step


def next_drop(ledger, number, on_day):
    """The first day the score goes down on its own, as (day, new score), or None.

    Works by walking forward one day at a time up to a year; slow but only called from the detail page.
    """
    now = score(ledger, number, on_day)
    for ahead in range(1, WINDOW_DAYS + 1):
        later = score(ledger, number, on_day + ahead)
        if later < now:
            return on_day + ahead, later
    return None


def site_ranking(ledger, site, on_day, top=10):
    """Staff at a site by score, highest first. People on zero are left out."""
    rows = []
    for emp in ledger.staff_at_site(site):
        pts = score(ledger, emp.number, on_day)
        if pts:
            rows.append((pts, emp.number, emp.name))
    rows.sort(key=lambda r: (-r[0], r[1]))
    return rows[:top]


def trigger_report(ledger, on_day, numbers=None):
    """Everyone at or over the first level: list of (number, points, level code)."""
    out = []
    for num in sorted(numbers if numbers is not None else ledger.employees):
        pts = score(ledger, num, on_day)
        code = level_code(pts)
        if code != "NONE":
            out.append((num, pts, code))
    return out


def detail_lines(ledger, number, on_day):
    emp = ledger.employee(number)
    spells = spells_for(ledger, number, on_day)
    pts = factor(spells)
    lvl = level_for(pts)
    lines = ["%s %s  Bradford %d (%s: %s)" % (number, emp.name, pts, lvl[1], lvl[2])]
    rows = [(i + 1, day_text(sp.first), day_text(sp.last), days_text(sp.days100)) for i, sp in enumerate(spells)]
    lines.extend(table(rows, (3, 10, 10, 6), ("#", "From", "To", "Days")))
    return lines


# --- the old calculation, kept for comparison with the intranet figures ------------------------
def bradford_old(spell_lengths):
    """Pre-2019 version: list of whole-day spell lengths. No window, no half days."""
    s = len(spell_lengths)
    return s * s * sum(spell_lengths)
