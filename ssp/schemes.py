"""Company sick pay, layered on top of statutory sick pay.

How it works
  * the employee's scheme group comes from the grade (GROUPS below)
  * length of service on the first day of the absence picks the band (BANDS); a band gives a number of
    FULL pay days and HALF pay days in any rolling 12 months, counted in qualifying days
  * on a FULL day the employee gets normal basic daily pay *including* SSP, so the company pays the
    difference (never less than nothing); on a HALF day half of normal pay including SSP, so the
    company pays the excess of half pay over SSP if there is any
  * waiting days are paid by the company at full pay for the groups that have pays_waiting set
  * days are drawn on in the order they were taken: full days first, then half days, from what is
    left in the rolling 12 months
  * agency staff (E9xxxx, not E973xx) are outside the scheme
  * staff who joined before 6 April 2015 stay on the OLD bands (grandfathered, HR memo 2015-03-02)

Normal pay is grade rate x 37.5 contracted hours / qualifying days that week.  Location allowances and
premiums are not part of sick pay (same as the 2012 scheme document, section 4).

Written 2015 for the new bands; the usage tracker was rewritten in 2017 to use rolling windows
instead of calendar-year counters (ticket PAY-1410).
"""

from paysuite.core.dates import week_commencing
from paysuite.ssp.dayutil import add_years, add_months, fmt_day
from paysuite.ssp.dayutil import make_day, has_key
from paysuite.ssp.entitlement import ST_PAID, ST_WAIT, ST_AGENCY
from paysuite.ssp.pence import div_half_up
from paysuite.ssp.rates import is_agency
from paysuite.tables.grades import GRADE_RATES

# grade -> scheme group
GROUPS = {
    "A1": "OPS",
    "A2": "OPS",
    "B1": "OPS",
    "B2": "OPS",
    "S1": "SUP",
    "NT": "NIGHT",
    "TR": "TRAINEE",
}

# group -> bands, each (min service in whole months, full days, half days); last matching row wins.
BANDS = {
    "OPS": [(0, 0, 0), (6, 10, 10), (24, 20, 20), (60, 40, 40), (120, 65, 65)],
    "SUP": [(0, 0, 0), (6, 20, 20), (24, 40, 40), (60, 65, 65)],
    "NIGHT": [(0, 0, 0), (12, 10, 10), (36, 25, 25)],
    "TRAINEE": [(0, 0, 0)],
}

# pre-April-2015 bands
OLD_BANDS = {
    "OPS": [(0, 0, 0), (3, 5, 5), (12, 15, 15), (36, 30, 30), (120, 60, 60)],
    "SUP": [(0, 0, 0), (3, 15, 15), (12, 30, 30), (60, 60, 60)],
    "NIGHT": [(0, 0, 0), (12, 5, 5), (36, 20, 20)],
    "TRAINEE": [(0, 0, 0)],
}

# group -> service months from which company pays the waiting days
PAYS_WAITING_FROM = {
    "OPS": 24,
    "SUP": 6,
    "NIGHT": None,       # never
    "TRAINEE": None,
}

GRANDFATHER_DATE = make_day(2015, 4, 6)

CONTRACT_HOURS_X10 = 375
WINDOW_YEARS = 1

TIER_FULL = "FULL"
TIER_HALF = "HALF"
TIER_NONE = "NONE"


class SchemeError(Exception):
    pass


def group_for(grade):
    if not has_key(GROUPS, grade):
        raise SchemeError("grade %r has no scheme group" % (grade,))
    return GROUPS[grade]


def service_months(hire_day, on_day):
    """Whole months of service on `on_day`.  0 when the hire date is in the future."""
    if hire_day is None or on_day < hire_day:
        return 0
    months = 0
    # count whole months one at a time: month-end hire dates make a division unreliable
    while months < 1200:
        if add_months(hire_day, months + 1) > on_day:
            break
        months += 1
    return months


def band_for(group, months, old=False):
    table = OLD_BANDS if old else BANDS
    chosen = None
    for row in table[group]:
        if months >= row[0]:
            chosen = row
    return chosen


class Entitlement(object):
    """What the scheme offers one employee for an absence."""

    def __init__(self, group, months, full, half, pays_waiting, old):
        self.group = group
        self.months = months
        self.full = full
        self.half = half
        self.pays_waiting = pays_waiting
        self.old = old

    def __repr__(self):
        return "<Entitlement %s %dm %d/%d%s>" % (self.group, self.months, self.full, self.half,
                                               self.old and " old" or "")


def entitlement_for(employee, grade, hire_day, first_day):
    """Entitlement object, or None for people outside the scheme (agency, unknown grade)."""
    if is_agency(employee):
        return None
    if grade not in GROUPS:
        return None
    group = GROUPS[grade]
    months = service_months(hire_day, first_day)
    old = hire_day is not None and hire_day < GRANDFATHER_DATE
    row = band_for(group, months, old)
    waiting_from = PAYS_WAITING_FROM[group]
    pays_waiting = waiting_from is not None and months >= waiting_from
    return Entitlement(group, months, row[1], row[2], pays_waiting, old)


# --- usage ------------------------------------------------------------------------------------------

class SchemeUsage(object):
    """Days of company sick pay already drawn, by employee.  A drawn day is (day, tier)."""

    def __init__(self):
        self._drawn = {}

    def draw(self, employee, day, tier):
        self._drawn.setdefault(employee, []).append((day, tier))

    def drawn_in_window(self, employee, on_day):
        """(full_used, half_used) in the 12 months ending the day before `on_day`."""
        start = add_years(on_day, -WINDOW_YEARS)
        full = half = 0
        for day, tier in self._drawn.get(employee, []):
            if start <= day < on_day:
                if tier == TIER_FULL:
                    full += 1
                elif tier == TIER_HALF:
                    half += 1
        return full, half

    def all_for(self, employee):
        return sorted(self._drawn.get(employee, []))

    def employees(self):
        return sorted(self._drawn)


def tier_sequence(full_left, half_left):
    """Generator of tiers: all remaining FULL days then all HALF, then NONE forever."""
    for _ in range(full_left):
        yield TIER_FULL
    for _ in range(half_left):
        yield TIER_HALF
    while True:
        yield TIER_NONE


def normal_week_pay(grade):
    return div_half_up(GRADE_RATES[grade] * CONTRACT_HOURS_X10, 10)


def normal_day_pay(grade, per_week):
    if per_week <= 0:
        return 0
    return div_half_up(normal_week_pay(grade), per_week)


class CompanyDay(object):
    __slots__ = ("day", "tier", "normal", "ssp", "company")

    def __init__(self, day, tier, normal, ssp, company):
        self.day = day
        self.tier = tier
        self.normal = normal
        self.ssp = ssp
        self.company = company

    def __repr__(self):
        return "<CompanyDay %s %s %d>" % (fmt_day(self.day), self.tier, self.company)


def layer_company_pay(results, ent, grade, usage, employee):
    """Company pay for each day of a spell's DayResults.  Returns list of CompanyDay for the days the
    scheme touches (paid or waiting days); records the draw on `usage`.

    `ent` may be None (outside the scheme) -- then the list is empty.
    """
    out = []
    if ent is None:
        return out
    # entitlement left is worked out once, on the first scheme day of the spell
    seq = None
    for r in results:
        if r.status not in (ST_PAID, ST_AGENCY, ST_WAIT):
            continue
        if r.status == ST_WAIT and not ent.pays_waiting:
            continue
        if seq is None:
            full_used, half_used = usage.drawn_in_window(employee, r.day)
            fl = ent.full - full_used
            hl = ent.half - half_used
            if fl < 0:
                fl = 0
            if hl < 0:
                hl = 0
            seq = tier_sequence(fl, hl)
        tier = next(seq)
        normal = normal_day_pay(grade, r.per_week)
        if tier == TIER_FULL:
            company = normal - r.amount
        elif tier == TIER_HALF:
            company = div_half_up(normal, 2) - r.amount
        else:
            company = 0
        if company < 0:
            company = 0
        if tier != TIER_NONE:
            usage.draw(employee, r.day, tier)
        out.append(CompanyDay(r.day, tier, normal, r.amount, company))
    return out


def weekly_company_totals(company_days):
    acc = {}
    for cd in company_days:
        monday = week_commencing(cd.day)
        acc[monday] = acc.get(monday, 0) + cd.company
    return sorted(acc.items())


def total_company(company_days):
    return sum([cd.company for cd in company_days])


def describe(ent):
    if ent is None:
        return "outside the company scheme"
    return "%s, %d months service: %d full + %d half days%s%s" % (
        ent.group, ent.months, ent.full, ent.half,
        ent.pays_waiting and ", waiting days paid" or "",
        ent.old and " (old bands)" or "")


def tiers_used(company_days):
    f = h = 0
    for cd in company_days:
        if cd.tier == TIER_FULL:
            f += 1
        elif cd.tier == TIER_HALF:
            h += 1
    return f, h


def combined_check(company_days):
    """Sanity: on FULL days ssp+company should come to normal pay unless SSP alone was higher.
    Returns the days where it does not (empty list when fine)."""
    bad = []
    for cd in company_days:
        if cd.tier == TIER_FULL and cd.ssp + cd.company != max(cd.normal, cd.ssp):
            bad.append(cd)
    return bad


# --- the 2012 scheme, still quoted in appeals -----------------------------------------------------
# Single table, no grade groups, calendar-year counters.  Nothing calls these now.

_SCHEME_2012 = [(0, 0), (6, 10), (24, 20), (60, 40)]


def _full_days_2012(months):
    best = 0
    for m, d in _SCHEME_2012:
        if months >= m:
            best = d
    return best


def scheme_2012_text():
    lines = []
    for m, d in _SCHEME_2012:
        lines.append("%3d months: %2d days full pay, %2d days half pay" % (m, d, d))
    return lines
