"""SSP entitlement: waiting days, daily rate, the 28 week maximum.

Refactored 2019 (the 2016 version was one 300-line function, see legacy_v1.calc_ssp_v1).  Now:

    run_chain(chain, ...)      walks the PIWs of a chain in order, updating the chain's running totals
    walk_spell(...)            generator of DayResult for every calendar day of one spell
    weekly_totals(results)     what to pay in each pay week

Rules applied here
  * waiting days: the first WAITING_DAYS qualifying days of a *chain* are unpaid; a linked PIW does not
    start a fresh set of waiting days.  Covid-19 / isolation absences between 13 Mar 2020 and
    24 Mar 2022 had none.
  * a paid day uses weekly rate / qualifying days in that week, rounded up to the penny, and the total
    for one week never goes over the weekly rate.
  * entitlement is kept in units (linking.UNITS_PER_WEEK per week) so that mixed patterns do not need
    fractions; a day costs UNITS_PER_WEEK // qualifying days in its week.
  * once the chain's 28 weeks are used up the days show as CAP and an SSP1 is due (forms.py).
"""

from paysuite.core.dates import week_commencing
from paysuite.ssp.dayutil import iter_days, make_day, fmt_day
from paysuite.ssp.linking import UNITS_PER_WEEK, MAX_UNITS
from paysuite.ssp.pence import div_half_up
from paysuite.ssp.rates import WAITING_DAYS, weekly_rate

ST_NONQ = "NQD"      # not a qualifying day
ST_WAIT = "WAIT"     # waiting day
ST_PAID = "PAID"
ST_CAP = "CAP"       # entitlement used up
ST_LEL = "LEL"       # average weekly earnings below the LEL
ST_DISQ = "DISQ"     # disqualified (maternity, custody, strike, ...)
ST_AGENCY = "AGCY"   # agency staff: entitlement worked out, paid by the agency

COVID_FIRST = make_day(2020, 3, 13)
COVID_LAST = make_day(2022, 3, 24)


class DayResult(object):
    __slots__ = ("day", "status", "per_week", "rate", "amount", "units")

    def __init__(self, day, status, per_week=0, rate=0, amount=0, units=0):
        self.day = day
        self.status = status
        self.per_week = per_week
        self.rate = rate
        self.amount = amount
        self.units = units

    def __repr__(self):
        return "<%s %s %d>" % (fmt_day(self.day), self.status, self.amount)


def waiting_days_for(spell):
    """Waiting days for a chain whose first PIW is `spell`."""
    reasons = spell.reasons()
    if reasons and all([r in ("COV", "ISOL") for r in reasons]):
        if COVID_FIRST <= spell.first <= COVID_LAST:
            return 0
    return WAITING_DAYS


def day_rate(day, per_week):
    """Daily rate in pence: weekly rate / qualifying days that week, rounded UP to the next penny."""
    weekly = weekly_rate(day)
    if per_week <= 0:
        return 0
    return -((-weekly) // per_week)


def unit_cost(per_week):
    if per_week <= 0:
        return 0
    return UNITS_PER_WEEK // per_week


def walk_spell(spell, chain, patterns, eligible, disqualified=None, agency=False):
    """Yield a DayResult for each calendar day of the spell, in order.

    `chain` supplies waiting days already served and units already used; the caller records the
    outcome on the chain afterwards (run_chain does).  `patterns` has pattern_on(employee, day).
    """
    disqualified = disqualified or {}
    waiting_left = waiting_days_for(chain.spells[0]) - chain.waiting_served
    if waiting_left < 0:
        waiting_left = 0
    units_left = MAX_UNITS - chain.used_units
    week_paid = {}
    week_cap = {}
    for day in iter_days(spell.first, spell.last):
        pat = patterns.pattern_on(spell.employee, day)
        if not pat.works(day):
            yield DayResult(day, ST_NONQ)
            continue
        per_week = pat.per_week(day)
        if day in disqualified:
            yield DayResult(day, ST_DISQ, per_week)
            continue
        if waiting_left > 0:
            waiting_left -= 1
            yield DayResult(day, ST_WAIT, per_week)
            continue
        if not eligible:
            yield DayResult(day, ST_LEL, per_week)
            continue
        if units_left <= 0:
            yield DayResult(day, ST_CAP, per_week)
            continue
        monday = week_commencing(day)
        rate = day_rate(day, per_week)
        if monday not in week_cap:
            week_cap[monday] = weekly_rate(day)
            week_paid[monday] = 0
        room = week_cap[monday] - week_paid[monday]
        amount = rate if rate <= room else room
        week_paid[monday] += amount
        cost = unit_cost(per_week)
        if cost > units_left:
            cost = units_left
        units_left -= cost
        status = ST_AGENCY if agency else ST_PAID
        yield DayResult(day, status, per_week, rate, amount, cost)


def run_chain(chain, patterns, awe, disq_by_spell=None, agency=False):
    """Work out every PIW of the chain.  Returns {id(spell): [DayResult]} in spell order is kept by
    chain.spells.  Updates chain.waiting_served / used_units / paid_*."""
    disq_by_spell = disq_by_spell or {}
    eligible = awe.passes
    out = {}
    for spell in chain.spells:
        results = list(walk_spell(spell, chain, patterns, eligible, disq_by_spell.get(id(spell)), agency))
        waits = len([r for r in results if r.status == ST_WAIT])
        paid = [r for r in results if r.status in (ST_PAID, ST_AGENCY)]
        units = sum([r.units for r in paid])
        pence = sum([r.amount for r in paid])
        chain.record(spell, waits, units, pence, len(paid))
        out[id(spell)] = results
    return out


def weekly_totals(results):
    """[(monday, days_paid, pence)] ordered, for the pay weeks with anything payable."""
    acc = {}
    for r in results:
        if r.status not in (ST_PAID, ST_AGENCY):
            continue
        monday = week_commencing(r.day)
        slot = acc.setdefault(monday, [0, 0])
        slot[0] += 1
        slot[1] += r.amount
    out = []
    for monday in sorted(acc):
        out.append((monday, acc[monday][0], acc[monday][1]))
    return out


def count_status(results, status):
    n = 0
    for r in results:
        if r.status == status:
            n += 1
    return n


def first_cap_day(results):
    for r in results:
        if r.status == ST_CAP:
            return r.day
    return None


def last_paid_day(results):
    best = None
    for r in results:
        if r.status in (ST_PAID, ST_AGENCY):
            best = r.day
    return best


def total_pence(results):
    return sum([r.amount for r in results if r.status in (ST_PAID, ST_AGENCY)])


def exhaustion_date(chain, patterns, from_day, limit_days=400):
    """Estimate the day the chain's entitlement runs out if the employee stays off from `from_day`
    (used by the long term sickness report).  Returns a day ordinal or None if not inside
    `limit_days`.  Ignores waiting days already served beyond what the chain has recorded."""
    units = chain.remaining_units()
    waiting = waiting_days_for(chain.spells[0]) - chain.waiting_served
    if waiting < 0:
        waiting = 0
    day = from_day
    for _ in range(limit_days):
        pat = patterns.pattern_on(chain.employee, day)
        if pat.works(day):
            if waiting > 0:
                waiting -= 1
            else:
                units -= unit_cost(pat.per_week(day))
                if units <= 0:
                    return day
        day += 1
    return None


def end_reason(chain, results_by_spell, as_of):
    """One of 'EXHAUSTED', 'NOT_ELIGIBLE', 'ONGOING', 'ENDED', 'NOTHING'."""
    last_spell = chain.spells[-1]
    last_results = results_by_spell[id(last_spell)]
    if chain.exhausted() and first_cap_day(last_results) is not None:
        return "EXHAUSTED"
    all_results = []
    for sp in chain.spells:
        all_results.extend(results_by_spell[id(sp)])
    if count_status(all_results, ST_LEL) and not total_pence(all_results):
        return "NOT_ELIGIBLE"
    if last_spell.open_ended and last_spell.last >= as_of:
        return "ONGOING"
    if total_pence(all_results) or count_status(all_results, ST_WAIT):
        return "ENDED"
    return "NOTHING"


def payable_in_week(results, monday):
    return sum([r.amount for r in results
                if r.status in (ST_PAID, ST_AGENCY) and week_commencing(r.day) == monday])


# kept from the 2016 version: floor rounding of the daily rate, which underpaid by a penny on
# 3-day patterns.  Replaced 2016-09 (PAY-1233); do not call.
def _old_day_rate(weekly, per_week):
    return weekly // per_week


def _units_to_weeks_text(units):
    whole = units // UNITS_PER_WEEK
    rest = div_half_up((units % UNITS_PER_WEEK) * 10, UNITS_PER_WEEK)
    if rest == 10:
        whole += 1
        rest = 0
    return "%d.%d" % (whole, rest)


def used_text(chain):
    return "%s of 28 weeks" % _units_to_weeks_text(chain.used_units)
