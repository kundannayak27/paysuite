"""Periods of incapacity for work (PIW).

An *absence* is one line from HR's absence export.  A *spell* is a run of absences for one employee
that touch or overlap (so a Monday-Wednesday absence followed by a Thursday-Friday one is a single
five-day spell).  A spell of four or more consecutive calendar days is a PIW and can carry SSP.
Linking of PIWs to one another is in linking.py.

Reason codes in the export
    SICK  illness, self certified or noted
    INJ   injury
    HOSP  hospital stay
    MH    mental health
    COV   covid-19 (2020-21 only; paid as SSP from day one, see entitlement.waiting_days_for)
    ISOL  isolating on instruction (same treatment as COV)
Anything else is not sickness.  MAT, PAT, ADOP, CUST, STRK, UNPD, ANNL, TRN, COMP are carried so a
sickness absence that overlaps them can be flagged and the overlapping days left out of SSP.
"""

from functools import cmp_to_key

from paysuite.ssp.dayutil import span, iter_days, overlap, fmt_day
from paysuite.ssp.rates import MIN_PIW_DAYS

SICK_REASONS = ("SICK", "INJ", "HOSP", "MH", "COV", "ISOL")
NO_SSP_REASONS = ("MAT", "PAT", "ADOP", "CUST", "STRK")
OTHER_REASONS = ("UNPD", "ANNL", "TRN", "COMP")

ALL_REASONS = SICK_REASONS + NO_SSP_REASONS + OTHER_REASONS


class Absence(object):
    __slots__ = ("claim_id", "employee", "grade", "first", "last", "reason", "fit_ref", "cc", "site",
                 "line")

    def __init__(self, claim_id, employee, grade, first, last, reason, fit_ref="", cc="", site="", line=0):
        self.claim_id = claim_id
        self.employee = employee
        self.grade = grade
        self.first = first
        self.last = last          # None = still off, no end date yet
        self.reason = reason
        self.fit_ref = fit_ref
        self.cc = cc
        self.site = site
        self.line = line

    def last_or(self, as_of):
        if self.last is None:
            return as_of
        return self.last

    def is_sick(self):
        return self.reason in SICK_REASONS

    def __repr__(self):
        return "Absence(%s %s %s..%s %s)" % (self.claim_id, self.employee, fmt_day(self.first),
                                             self.last is None and "open" or fmt_day(self.last), self.reason)


class Spell(object):
    """A run of touching sickness absences."""

    def __init__(self, employee, first, last, open_ended=False):
        self.employee = employee
        self.first = first
        self.last = last          # for an open spell this is the as-of day it was built at
        self.open_ended = open_ended
        self.absences = []
        self.grade = None
        self.cc = None
        self.site = None

    def add(self, absence):
        self.absences.append(absence)
        if absence.grade:
            self.grade = absence.grade
        if absence.cc:
            self.cc = absence.cc
        if absence.site:
            self.site = absence.site

    def length(self):
        return span(self.first, self.last)

    def is_piw(self):
        return self.length() >= MIN_PIW_DAYS

    def reasons(self):
        seen = []
        for a in self.absences:
            if a.reason not in seen:
                seen.append(a.reason)
        return seen

    def fit_refs(self):
        refs = []
        for a in self.absences:
            if a.fit_ref and a.fit_ref not in refs:
                refs.append(a.fit_ref)
        return refs

    def contains(self, day):
        return self.first <= day <= self.last

    def days(self):
        return list(iter_days(self.first, self.last))

    def key(self):
        return (self.employee, self.first)

    def __repr__(self):
        return "Spell(%s %s..%s%s)" % (self.employee, fmt_day(self.first), fmt_day(self.last),
                                       self.open_ended and " open" or "")


def _cmp_absence(a, b):
    # old-style comparison, kept from the 2014 code (py2 sorted(cmp=...))
    if a.employee != b.employee:
        return -1 if a.employee < b.employee else 1
    if a.first != b.first:
        return -1 if a.first < b.first else 1
    if a.claim_id != b.claim_id:
        return -1 if a.claim_id < b.claim_id else 1
    return 0


def sort_absences(absences):
    return sorted(absences, key=cmp_to_key(_cmp_absence))


def build_spells(absences, as_of):
    """Merge touching/overlapping sickness absences into spells.  Returns {employee: [Spell...]},
    spells in date order.  Absences with a last day before the first are ignored (HR keys them
    by mistake; the loader already warned)."""
    out = {}
    cur = None
    for a in sort_absences(absences):
        if not a.is_sick():
            continue
        last = a.last_or(as_of)
        if last < a.first:
            continue
        if cur is not None and cur.employee == a.employee and a.first <= cur.last + 1:
            if last > cur.last:
                cur.last = last
            if a.last is None:
                cur.open_ended = True
            cur.add(a)
            continue
        cur = Spell(a.employee, a.first, last, open_ended=(a.last is None))
        cur.add(a)
        out.setdefault(a.employee, []).append(cur)
    return out


def piws_only(spells):
    return [s for s in spells if s.is_piw()]


def short_spells(spells):
    return [s for s in spells if not s.is_piw()]


# --- non-SSP overlap -----------------------------------------------------------------------------

def disqualified_days(spell, absences, as_of):
    """Days of the spell that overlap a non-SSP absence (maternity, custody, strike ...) for the same
    employee.  Returns a sorted list of day ordinals."""
    bad = {}
    for a in absences:
        if a.employee != spell.employee or a.reason not in NO_SSP_REASONS:
            continue
        lo = max(a.first, spell.first)
        hi = min(a.last_or(as_of), spell.last)
        d = lo
        while d <= hi:
            bad[d] = a.reason
            d += 1
    days = list(bad.keys())
    days.sort()
    return days, bad


def overlap_report(spell, absences, as_of):
    """Text lines for the case file when a sickness spell overlaps something that stops SSP."""
    lines = []
    for a in absences:
        if a.employee != spell.employee or a.reason not in NO_SSP_REASONS:
            continue
        n = overlap(a.first, a.last_or(as_of), spell.first, spell.last)
        if n:
            lines.append("%s overlaps %s %s..%s (%d days)" % (spell.employee, a.reason, fmt_day(a.first),
                                                           a.last is None and "open" or fmt_day(a.last), n))
    return lines


# --- closing and trimming ------------------------------------------------------------------------

def close_open(spell, last_day):
    """HR keys the return-to-work date; close an open spell at the day before it."""
    if not spell.open_ended:
        raise ValueError("spell is not open")
    if last_day < spell.first:
        raise ValueError("return date before first day")
    spell.last = last_day
    spell.open_ended = False
    return spell


def trim_to(spell, first, last):
    """New Spell limited to an inclusive range; None if nothing is left.  Used when only part of a
    spell is wanted for a report window."""
    lo = max(spell.first, first)
    hi = min(spell.last, last)
    if hi < lo:
        return None
    t = Spell(spell.employee, lo, hi, open_ended=spell.open_ended and hi == spell.last)
    for a in spell.absences:
        t.add(a)
    return t


def spells_in_window(spell_map, first, last):
    """All spells (any employee) that touch the window, as a flat date-ordered list."""
    flat = []
    for emp in spell_map:
        for s in spell_map[emp]:
            if s.last >= first and s.first <= last:
                flat.append(s)
    flat.sort(key=lambda s: (s.first, s.employee))
    return flat


def frequency_count(spells, first, last):
    """Number of spells (any length) starting in the window -- the S in the Bradford score."""
    n = 0
    for s in spells:
        if first <= s.first <= last:
            n += 1
    return n


def days_lost(spells, first, last):
    total = 0
    for s in spells:
        total += overlap(s.first, s.last, first, last)
    return total


def bradford(spells, first, last):
    """S*S*D over a window (usually 52 weeks)."""
    s = frequency_count(spells, first, last)
    d = days_lost(spells, first, last)
    return s * s * d


def describe_spell(spell):
    tail = ""
    if spell.open_ended:
        tail = " (open)"
    return "%s %s to %s, %d days%s, %s" % (spell.employee, fmt_day(spell.first), fmt_day(spell.last),
                                         spell.length(), tail, ",".join(spell.reasons()))


# --- Rejected idea, kept for reference -------------------------------------------------------------
# In 2015 HR wanted part-day absences ("home at lunchtime") to be recorded as half days and
# counted towards the four-day test.  HMRC guidance says only whole calendar days count, so the
# half-day field was never added.  The helper below is what was drafted.

def _half_day_equivalent(hours, contracted_hours):
    if contracted_hours <= 0:
        return 0
    return hours * 2 // contracted_hours
