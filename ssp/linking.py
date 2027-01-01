"""Linked periods of incapacity.

Two PIWs for the same employee are *linked* when they are separated by 8 weeks (56 days) or less.
Linked PIWs count as one for the waiting days and for the 28 week maximum.  A chain of linked PIWs
ends when the next PIW is more than 8 weeks after the previous, or when three years have gone by
since the first day of the chain (the three year rule).

Gap convention: the gap is the number of whole days *between* the last day of one PIW and the first
day of the next.  A PIW ending Friday 1 Jan and the next starting Monday 4 Jan have a gap of 2.
(Until 2016-03 the old code used next.first - prev.last, one more, which failed to link PIWs
that were exactly 56 days apart.  See ticket PAY-1178; the claims affected were re-run.)

COV/ISOL-only spells (2020-21): the rules said they were not linked to ordinary sickness and could not
be linked to each other for the three year rule, so they sit in their own chains.
"""

from paysuite.ssp.dayutil import add_years, fmt_day, span
from paysuite.ssp.rates import LINK_GAP_DAYS, LINK_MAX_YEARS, MAX_WEEKS

COVID_REASONS = ("COV", "ISOL")

# units: a week of entitlement is UNITS_PER_WEEK, a day on an n-day week costs UNITS_PER_WEEK // n.
# 420 = lcm(1..7), so every pattern divides it.  Defined here as chains keep the running total.
UNITS_PER_WEEK = 420
MAX_UNITS = MAX_WEEKS * UNITS_PER_WEEK


class Chain(object):
    """One or more linked PIWs for one employee."""

    def __init__(self, employee, kind="N"):
        self.employee = employee
        self.kind = kind            # 'N' normal, 'C' covid-only
        self.spells = []
        self.used_units = 0         # entitlement used so far (filled in by entitlement.run_chain)
        self.waiting_served = 0     # waiting days already served in this chain
        self.paid_days = 0
        self.paid_pence = 0
        self.history = []           # [(spell, waiting_used, units_used, pence)]

    @property
    def first(self):
        return self.spells[0].first

    @property
    def last(self):
        return self.spells[-1].last

    def add(self, spell):
        self.spells.append(spell)

    def is_linked(self):
        return len(self.spells) > 1

    def three_year_limit(self):
        return add_years(self.first, LINK_MAX_YEARS)

    def remaining_units(self):
        left = MAX_UNITS - self.used_units
        if left < 0:
            return 0
        return left

    def exhausted(self):
        return self.used_units >= MAX_UNITS

    def record(self, spell, waiting_used, units_used, pence, days_paid=0):
        self.waiting_served += waiting_used
        self.used_units += units_used
        self.paid_pence += pence
        self.paid_days += days_paid
        self.history.append((spell, waiting_used, units_used, pence))

    def weeks_used(self):
        """Entitlement used, in weeks to one decimal place (float, display only)."""
        return self.used_units / float(UNITS_PER_WEEK)

    def __repr__(self):
        return "<Chain %s %s..%s n=%d>" % (self.employee, fmt_day(self.first), fmt_day(self.last),
                                           len(self.spells))


def gap_days(prev_spell, next_spell):
    """Whole days between two spells (see module docstring)."""
    return next_spell.first - prev_spell.last - 1


def spell_kind(spell):
    reasons = spell.reasons()
    if reasons and all([r in COVID_REASONS for r in reasons]):
        return "C"
    return "N"


def links_to(prev_spell, next_spell, chain_first):
    """True if next_spell continues the chain that began on chain_first and ended with prev_spell."""
    if spell_kind(prev_spell) != spell_kind(next_spell):
        return False
    if gap_days(prev_spell, next_spell) > LINK_GAP_DAYS:
        return False
    if next_spell.first >= add_years(chain_first, LINK_MAX_YEARS):
        return False
    return True


def link_spells(piws):
    """Chains for one employee's PIWs (spells already filtered to PIWs, date ordered).

    >>> chains = link_spells(piws)   # doctest-ish, see casework
    """
    chains = []
    last_by_kind = {}
    for sp in piws:
        kind = spell_kind(sp)
        cur = last_by_kind.get(kind)
        if cur is not None and links_to(cur.spells[-1], sp, cur.first):
            cur.add(sp)
            continue
        cur = Chain(sp.employee, kind)
        cur.add(sp)
        chains.append(cur)
        last_by_kind[kind] = cur
    return chains


def link_all(spell_map):
    """{employee: [Chain]} from the {employee: [Spell]} map made by incapacity.build_spells."""
    out = {}
    for emp in spell_map:
        piws = [s for s in spell_map[emp] if s.is_piw()]
        if piws:
            out[emp] = link_spells(piws)
    return out


def chain_for(chains, spell):
    for ch in chains:
        for s in ch.spells:
            if s is spell:
                return ch
    return None


def gaps(chain):
    """Generator of (prev_spell, next_spell, gap) along a chain."""
    for i in range(1, len(chain.spells)):
        a, b = chain.spells[i - 1], chain.spells[i]
        yield a, b, gap_days(a, b)


def would_link(prev_spell, new_first):
    """Used by the HR 'will this link?' screen.  `new_first` is the proposed first day of a new
    absence.  Returns (linked, gap)."""
    g = new_first - prev_spell.last - 1
    return g <= LINK_GAP_DAYS, g


def broken_by_three_year_rule(chain, spell):
    return spell.first >= chain.three_year_limit()


def chain_span_days(chain):
    return span(chain.first, chain.last)


def linked_summary_lines(chain):
    out = []
    out.append("Chain %s from %s, %d PIW(s)%s" % (chain.employee, fmt_day(chain.first), len(chain.spells),
                                                   chain.kind == "C" and " [covid]" or ""))
    for a, b, g in gaps(chain):
        out.append("  %s -> %s gap %d day(s)" % (fmt_day(a.last), fmt_day(b.first), g))
    return out


# --- earlier approach (2014-2016) --------------------------------------------------------------
# Linking was done by comparing each PIW to the one before only, with no chain object; the used
# entitlement was recomputed from scratch each time.  Kept because legacy_v1 calls it.

def old_link_flags(piws):
    """List of booleans, True where piws[i] links to piws[i-1] (first is always False)."""
    flags = []
    for i in range(len(piws)):
        if i == 0:
            flags.append(False)
        else:
            flags.append(piws[i].first - piws[i - 1].last <= LINK_GAP_DAYS)
    return flags
