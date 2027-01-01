"""Leave year boundaries.

Every contract names the day its leave year turns over: 1 January, 1 April, 6 April, the anniversary of
the contract start, or a fixed month and day. A leave year runs from that day to the day before it comes
round again. Days are ordinals throughout (``paysuite.core.dates``).

The functions here are written as small generators so that a caller can walk the years of a contract
without building lists.
"""

from paysuite.accrual import constants as K
from paysuite.accrual import util
from paysuite.core import dates


class LeaveYear(object):
    """First and last day of one leave year, both inclusive."""

    __slots__ = ("start", "end")

    def __init__(self, start, end):
        self.start = start
        self.end = end

    @property
    def length(self):
        return self.end - self.start + 1

    def contains(self, day):
        return self.start <= day <= self.end

    def next(self, contract):
        return containing(contract, self.end + 1)

    def previous(self, contract):
        return containing(contract, self.start - 1)

    def __eq__(self, other):
        return isinstance(other, LeaveYear) and (self.start, self.end) == (other.start, other.end)

    def __hash__(self):
        return hash((self.start, self.end))

    def __lt__(self, other):
        return self.start < other.start

    def __repr__(self):
        return "LeaveYear(%s..%s)" % (dates.day_text(self.start), dates.day_text(self.end))


_FIXED_STARTS = {
    K.YEAR_CALENDAR: (1, 1),
    K.YEAR_APRIL: (4, 1),
    K.YEAR_TAX: (4, 6),
}


def anchor_month_day(contract):
    """(month, day) on which the contract's leave years begin."""
    kind = contract.year_kind
    if kind in _FIXED_STARTS:
        return _FIXED_STARTS[kind]
    if kind == K.YEAR_ANNIVERSARY:
        if contract.start_day is None:
            return 1, 1
        return util.month_day(contract.start_day)
    if kind == K.YEAR_CUSTOM:
        return contract.year_month, contract.year_dom
    return 1, 1


def anchor(contract, year):
    """The day the leave year starting in calendar ``year`` begins."""
    month, dom = anchor_month_day(contract)
    return util.make_day(year, month, dom)


def containing(contract, day):
    """The leave year that holds ``day``.

    For an anniversary contract the very first year starts on the contract start day itself.
    """
    year = util.year_of(day)
    start = anchor(contract, year)
    if start > day:
        start = anchor(contract, year - 1)
    end = anchor(contract, util.year_of(start) + 1) - 1
    return LeaveYear(start, end)


def years_between(contract, first_day, last_day):
    """Leave years touched by the range, oldest first."""
    year = containing(contract, first_day)
    while year.start <= last_day:
        yield year
        year = containing(contract, year.end + 1)


def boundary_days(contract, first_day, last_day):
    """Days in the range on which a new leave year begins (not counting ``first_day`` unless it is one)."""
    for year in years_between(contract, first_day, last_day):
        if first_day <= year.start <= last_day:
            yield year.start


def split_at_boundary(contract, first_day, last_day):
    """Cut a range of days at leave year boundaries: yields (LeaveYear, from_day, to_day)."""
    if last_day < first_day:
        return
    for year in years_between(contract, first_day, last_day):
        lo = max(first_day, year.start)
        hi = min(last_day, year.end)
        if lo <= hi:
            yield year, lo, hi


def crosses_boundary(contract, first_day, last_day):
    return containing(contract, first_day).end < last_day


def days_to_year_end(contract, day):
    """Days left in the leave year after ``day`` (0 on the last day)."""
    return containing(contract, day).end - day


def label(year):
    return "%s to %s" % (dates.day_text(year.start), dates.day_text(year.end))


def short_label(year):
    """'2026/27' for a year that straddles two calendar years, '2026' for one inside a calendar year."""
    first = util.year_of(year.start)
    last = util.year_of(year.end)
    if first == last:
        return "%d" % first
    return "%d/%02d" % (first, last % 100)


# --- service within a year ------------------------------------------------------------------------

def service_range(contract, year):
    """(first, last) day of the contract that lies inside ``year``, or None if none does."""
    lo = year.start
    hi = year.end
    if contract.start_day is not None:
        lo = max(lo, contract.start_day)
    if contract.end_day is not None:
        hi = min(hi, contract.end_day)
    if hi < lo:
        return None
    return lo, hi


def service_days(contract, year):
    got = service_range(contract, year)
    if got is None:
        return 0
    return got[1] - got[0] + 1


def service_fraction(contract, year):
    """Share of the leave year spent on the contract, as (numerator, denominator) in days."""
    return service_days(contract, year), year.length


def is_first_year(contract, year):
    return contract.start_day is not None and year.contains(contract.start_day)


def is_final_year(contract, year):
    return contract.end_day is not None and year.contains(contract.end_day)


def year_number(contract, year):
    """0 for the year the contract began in, 1 for the next, and so on."""
    if contract.start_day is None:
        return 0
    n = 0
    probe = containing(contract, contract.start_day)
    while probe.start < year.start:
        probe = containing(contract, probe.end + 1)
        n += 1
    return n


def whole_months_served(contract, year, as_of):
    """Complete calendar months of service in ``year`` up to and including ``as_of``.

    Used by the starter rule: a new starter accrues a twelfth of the year for each completed month.
    """
    got = service_range(contract, year)
    if got is None or as_of < got[0]:
        return 0
    first = got[0]
    last = min(as_of, got[1])
    months = 0
    while True:
        edge = util.add_months(first, months + 1) - 1
        if edge > last:
            break
        months += 1
    return months


# --- pay weeks -------------------------------------------------------------------------------------

def week_starts(year):
    """Mondays of every pay week that overlaps the year."""
    wc = dates.week_commencing(year.start)
    while wc <= year.end:
        yield wc
        wc += 7


def weeks_in_year(year):
    return sum(1 for _ in week_starts(year))


def full_weeks_in_year(year):
    """Pay weeks that lie wholly inside the year."""
    return sum(1 for wc in week_starts(year) if wc >= year.start and wc + 6 <= year.end)


def week_before(year):
    """Monday of the last pay week that ends before the year begins."""
    return dates.week_commencing(year.start - 7)


# --- changes of year basis ----------------------------------------------------------------------------

def transitional_years(old, new, change_day):
    """When HR move someone from one year basis to another, the old year is cut short.

    Yields the (short) closing year of the old basis, ending the day before ``change_day``, and then
    the (short) opening year of the new basis that runs until its first natural boundary.
    """
    closing = containing(old, change_day - 1)
    yield LeaveYear(closing.start, change_day - 1)
    natural = containing(new, change_day)
    yield LeaveYear(change_day, natural.end)


def transition_fraction(short_year, full_year):
    """Pro-rata share for a cut-short year: (numerator, denominator) in days."""
    return short_year.length, full_year.length


def with_year_basis(contract, kind, month=1, dom=1):
    """Set the year basis on a contract and return it (month and dom only matter for MMDD)."""
    contract.year_kind = kind
    if kind in _FIXED_STARTS:
        contract.year_month, contract.year_dom = _FIXED_STARTS[kind]
    elif kind == K.YEAR_CUSTOM:
        contract.year_month, contract.year_dom = month, dom
    return contract


def parse_basis(contract, text):
    """Apply a contract-file year column: 'CAL', 'APR', 'TAX', 'ANNIV' or 'MM-DD'. False if not understood."""
    text = text.strip().upper()
    if text in (K.YEAR_CALENDAR, K.YEAR_APRIL, K.YEAR_TAX, K.YEAR_ANNIVERSARY):
        with_year_basis(contract, text)
        return True
    if len(text) == 5 and text[2] == "-" and text[:2].isdigit() and text[3:].isdigit():
        month, dom = int(text[:2]), int(text[3:])
        if 1 <= month <= 12 and 1 <= dom <= 31:
            with_year_basis(contract, K.YEAR_CUSTOM, month, dom)
            return True
    return False


# Before the 2019 review every contract ran on the calendar year and this was all there was.
def legacy_year_for(day):
    year = util.year_of(day)
    return LeaveYear(util.make_day(year, 1, 1), util.make_day(year, 12, 31))


def year_table(contract, first_day, last_day):
    """Rows (label, start text, end text, length, service days) for the years in a range; one per year."""
    for year in years_between(contract, first_day, last_day):
        yield short_label(year), dates.day_text(year.start), dates.day_text(year.end), year.length, \
            service_days(contract, year)


def next_boundary(contract, day):
    """First day of the leave year after the one holding ``day``."""
    return containing(contract, day).end + 1


def same_year(contract, a, b):
    return containing(contract, a) == containing(contract, b)
