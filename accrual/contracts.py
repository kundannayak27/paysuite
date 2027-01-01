"""Contract records for holiday purposes.

Only the parts of a contract that matter for holiday are held here: how holiday is accrued, when the
leave year turns over, the contracted pattern of work and what happens to unused leave. HR keep the
real contracts; we get a pipe-separated extract (see ``textio.read_contracts``).

Employees can have several contracts over time (a change of hours starts a new one), so the book keeps
a list per staff number, oldest first.
"""

from paysuite.accrual import constants as K
from paysuite.accrual import util
from paysuite.tables import grades


class Contract(object):
    """One contract. Plain attributes; nothing is validated on assignment (see ``problems``)."""

    __slots__ = ("staff", "method", "year_kind", "year_month", "year_dom", "start_day", "end_day",
                 "week_minutes", "tenths_days", "day_minutes", "annual_minutes", "rolled_up",
                 "rolled_bp", "carry_rule", "carry_days", "agency", "grade", "site", "cc", "note")

    def __init__(self, staff, method=K.METHOD_PCT_HOURS, start_day=None):
        self.staff = staff
        self.method = method
        self.year_kind = K.YEAR_CALENDAR
        self.year_month = 1
        self.year_dom = 1
        self.start_day = start_day
        self.end_day = None
        self.week_minutes = K.DEFAULT_WEEK_MINUTES
        self.tenths_days = 50            # days worked a week, in tenths (2.5 days is 25)
        self.day_minutes = K.DEFAULT_DAY_MINUTES
        self.annual_minutes = 0          # annualised contracts only
        self.rolled_up = False
        self.rolled_bp = K.ACCRUAL_BP
        self.carry_rule = K.CARRY_STATUTORY
        self.carry_days = 0
        self.agency = staff.startswith("E9") and not staff.startswith("E973")
        self.grade = None
        self.site = None
        self.cc = None
        self.note = ""

    # -- derived figures ---------------------------------------------------------------------------
    @property
    def days_per_week(self):
        return self.tenths_days / 10.0

    def statutory_minutes(self):
        """Statutory annual entitlement in minutes: 5.6 times the working week, at most 28 days."""
        by_week = util.round_div(self.week_minutes * K.STATUTORY_TENTHS, 10)
        cap = K.STATUTORY_CAP_DAYS * self.day_minutes
        return min(by_week, cap)

    def directive_minutes(self):
        """The first four weeks of the entitlement (carry-over rules treat these differently)."""
        full = util.round_div(self.week_minutes * K.DIRECTIVE_TENTHS, 10)
        return min(full, self.statutory_minutes())

    def additional_minutes(self):
        return self.statutory_minutes() - self.directive_minutes()

    def entitlement_days(self):
        """Statutory entitlement in days, to a hundredth, as an int number of hundredths."""
        return util.round_div(self.statutory_minutes() * 100, self.day_minutes)

    def active_on(self, day):
        if self.start_day is not None and day < self.start_day:
            return False
        if self.end_day is not None and day > self.end_day:
            return False
        return True

    def hourly_pence(self):
        """Basic hourly rate for the contract's grade, or None when the grade is not on the table."""
        if self.grade is None:
            return None
        return grades.GRADE_RATES.get(self.grade.upper())

    def key(self):
        return (self.staff, self.start_day if self.start_day is not None else 0)

    def __repr__(self):
        return "Contract(%s %s from %s)" % (self.staff, self.method,
                                            self.start_day if self.start_day is None else
                                            util.day_label(self.start_day))


def problems(contract):
    """List of things wrong with a contract, each a short text. Empty means usable."""
    out = []
    if not contract.staff or contract.staff[0] != "E" or not contract.staff[1:].isdigit():
        out.append("bad staff number %r" % (contract.staff,))
    elif not 4 <= len(contract.staff) - 1 <= 6:
        out.append("staff number length")
    if contract.method not in K.ALL_METHODS:
        out.append("unknown method %s" % contract.method)
    if contract.week_minutes <= 0 or contract.week_minutes > 60 * 60:
        out.append("week of %d minutes" % contract.week_minutes)
    if contract.day_minutes < 60 or contract.day_minutes > 12 * 60:
        out.append("day of %d minutes" % contract.day_minutes)
    if not 5 <= contract.tenths_days <= 70:
        out.append("days a week %d tenths" % contract.tenths_days)
    if contract.method == K.METHOD_ANNUALISED and contract.annual_minutes <= 0:
        out.append("annualised contract without annual hours")
    if contract.rolled_up and contract.method not in (K.METHOD_NONE, K.METHOD_PCT_HOURS):
        out.append("rolled-up contract with method %s" % contract.method)
    if contract.start_day is not None and contract.end_day is not None:
        if contract.end_day < contract.start_day:
            out.append("ends before it starts")
    if contract.year_kind == K.YEAR_ANNIVERSARY and contract.start_day is None:
        out.append("anniversary year without a start date")
    if contract.carry_rule == K.CARRY_AGREED and contract.carry_days <= 0:
        out.append("agreed carry-over without days")
    if contract.grade is not None and contract.grade.upper() not in grades.GRADE_RATES:
        out.append("grade %s not on the table" % contract.grade)
    return out


class ContractBook(object):
    """All contracts, looked up by staff number."""

    def __init__(self):
        self._by_staff = {}

    def add(self, contract):
        rows = self._by_staff.setdefault(contract.staff, [])
        rows.append(contract)
        rows.sort(key=lambda c: c.start_day if c.start_day is not None else 0)
        return contract

    def staff_numbers(self):
        return sorted(self._by_staff, key=lambda s: int(s[1:]))

    def all(self):
        for staff in self.staff_numbers():
            for contract in self._by_staff[staff]:
                yield contract

    def history(self, staff):
        return list(self._by_staff.get(staff, ()))

    def on(self, staff, day):
        """The contract in force on ``day``; the latest one that has started, or None."""
        found = None
        for contract in self._by_staff.get(staff, ()):
            if contract.active_on(day):
                found = contract
        return found

    def latest(self, staff):
        rows = self._by_staff.get(staff)
        return rows[-1] if rows else None

    def __len__(self):
        return sum(len(rows) for rows in self._by_staff.values())

    def __contains__(self, staff):
        return staff in self._by_staff


def overlaps(book):
    """Pairs of contracts for the same person that overlap in time (HR sometimes forget an end date)."""
    for staff in book.staff_numbers():
        rows = book.history(staff)
        for left, right in zip(rows, rows[1:]):
            if left.end_day is None or right.start_day is None:
                if left.end_day is None and right.start_day is not None:
                    yield left, right
                continue
            if left.end_day >= right.start_day:
                yield left, right


def close_open_ends(book):
    """Give an open-ended contract the day before its successor starts. Returns how many it changed."""
    changed = 0
    for staff in book.staff_numbers():
        rows = book.history(staff)
        for left, right in zip(rows, rows[1:]):
            if left.end_day is None and right.start_day is not None:
                left.end_day = right.start_day - 1
                changed += 1
    return changed


def part_time_fraction(contract, full_week=K.DEFAULT_WEEK_MINUTES):
    """Contracted week as a (numerator, denominator) share of a full 40 hour week."""
    return contract.week_minutes, full_week


def working_days_in_year(contract):
    """Days the person is contracted to work in a 52 week year, in tenths."""
    return contract.tenths_days * 52


def same_pattern(a, b):
    """True when two contracts carry the same working pattern (a change of method alone is not one)."""
    return (a.week_minutes == b.week_minutes and a.tenths_days == b.tenths_days and
            a.day_minutes == b.day_minutes)


# Kept from the 2019 clean-up. Nothing calls it any more; the carry rules moved to carryover.py.
def default_carry_rule(agency):
    if agency:
        return K.CARRY_NONE
    return K.CARRY_STATUTORY


def expiring(book, first_day, last_day):
    """Contracts that end between the two days, soonest first (HR use this to prepare leaver settlements)."""
    rows = [c for c in book.all() if c.end_day is not None and first_day <= c.end_day <= last_day]
    return sorted(rows, key=lambda c: (c.end_day, int(c.staff[1:])))


def summary_lines(book):
    """Counts by method and by leave year basis, as text lines."""
    by_method = {}
    by_year = {}
    for contract in book.all():
        by_method[contract.method] = by_method.get(contract.method, 0) + 1
        by_year[contract.year_kind] = by_year.get(contract.year_kind, 0) + 1
    yield "CONTRACTS %d FOR %d PEOPLE" % (len(book), len(book.staff_numbers()))
    for code in sorted(by_method):
        yield "  method %-8s %d" % (code, by_method[code])
    for code in sorted(by_year):
        yield "  year   %-8s %d" % (code, by_year[code])


def by_site(book):
    """{site: [staff numbers]} for contracts that name a site."""
    out = {}
    for contract in book.all():
        if contract.site:
            out.setdefault(contract.site, []).append(contract.staff)
    return out
