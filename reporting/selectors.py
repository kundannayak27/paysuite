"""Walking lists of EmployeePay.

The management packs all want the same few cuts (by month, site, grade, week, cost centre) so
the accumulation lives here. ``Cube`` was added for the 2019 overtime analysis and has been
growing measures ever since; be careful reordering ``MEASURES``, the BI export uses it for
column order.
"""

from paysuite.core import dates
from paysuite.tables import cost_centres, grades, sites

# Employer on-cost and agency fee, in percent. Restated here because the pack must not import
# the pay engine (it is run on the reporting box without the calc package configured).
ONCOST_PCT = 12
AGENCY_FEE_PCT = 18

UNKNOWN = "?"

MEASURES = ("lines", "paid", "regular", "overtime", "night", "pay", "extra", "night_pay",
            "allowance", "callin_pay", "rest_pay", "holiday_lines", "seventh_lines")


def half_up(numer, denom):
    """Integer division rounding half up, non-negative or negative numerators."""
    if numer < 0:
        return -half_up(-numer, denom)
    return (numer * 2 + denom) // (denom * 2)


def oncost(emp):
    """Employer on-cost for an employee in pence.

    Direct staff carry 12% on gross; agency staff are invoiced gross plus an 18% fee instead
    and carry no separate on-cost.
    """
    pct = AGENCY_FEE_PCT if emp.agency else ONCOST_PCT
    return half_up(emp.gross * pct, 100)


def employer_cost(emp):
    return emp.gross + oncost(emp)


def line_site(line):
    return line.shift.site or UNKNOWN


def line_grade(line):
    # grades come off the terminals upper-cased but the odd lower-case one got in during 2022
    g = (line.shift.grade or UNKNOWN).upper()
    return g


def line_cc(line):
    return line.shift.cc or UNKNOWN


def line_month(line):
    return dates.day_text(line.day)[:7]


def line_week(line):
    return dates.week_commencing(line.day)


def line_day_text(line):
    return dates.day_text(line.day)


def region_of_site(site):
    return sites.region_of(site)


def grade_rate(grade):
    try:
        return grades.hourly_rate(grade)
    except KeyError:
        return 0


def cc_name(code):
    return cost_centres.describe(code)


def iter_lines(staff):
    for emp in staff:
        for line in emp.lines:
            yield emp, line


def months_present(staff):
    seen = set()
    for _emp, line in iter_lines(staff):
        seen.add(line_month(line))
    return sorted(seen)


def day_span(staff):
    """(first_day, last_day) ordinals over all lines, or (None, None)."""
    lo = hi = None
    for _emp, line in iter_lines(staff):
        if lo is None or line.day < lo:
            lo = line.day
        if hi is None or line.day > hi:
            hi = line.day
    return lo, hi


def split_direct_agency(staff):
    direct = [e for e in staff if not e.agency]
    agency = [e for e in staff if e.agency]
    return direct, agency


def in_month(staff, ym):
    """Pairs (emp, line) for lines whose start day falls in month ym ('YYYY-MM')."""
    return [(e, l) for e, l in iter_lines(staff) if line_month(l) == ym]


class Cell(object):
    __slots__ = MEASURES + ("people",)

    def __init__(self):
        for name in MEASURES:
            setattr(self, name, 0)
        self.people = set()

    def add(self, emp, line):
        self.lines += 1
        self.paid += line.paid
        self.regular += line.regular
        self.overtime += line.overtime
        self.night += line.night
        self.pay += line.basic
        self.extra += line.extra
        self.night_pay += line.night_pay
        self.allowance += line.allowance
        self.callin_pay += line.callin_pay
        self.rest_pay += line.rest_pay
        if line.holiday:
            self.holiday_lines += 1
        if line.seventh:
            self.seventh_lines += 1
        self.people.add(emp.name)

    @property
    def total(self):
        return (self.pay + self.extra + self.night_pay + self.allowance + self.callin_pay
                + self.rest_pay)

    @property
    def headcount(self):
        return len(self.people)

    def merge(self, other):
        for name in MEASURES:
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.people |= other.people


class Cube(object):
    """Cells keyed by a tuple built from (emp, line) with ``keyfunc``."""

    def __init__(self, keyfunc):
        self.keyfunc = keyfunc
        self.cells = {}

    def feed(self, staff):
        for emp, line in iter_lines(staff):
            self.feed_one(emp, line)
        return self

    def feed_one(self, emp, line):
        key = self.keyfunc(emp, line)
        cell = self.cells.get(key)
        if cell is None:
            cell = self.cells[key] = Cell()
        cell.add(emp, line)

    def keys(self):
        return sorted(self.cells)

    def get(self, key):
        return self.cells.get(key) or Cell()

    def grand(self):
        out = Cell()
        for cell in self.cells.values():
            out.merge(cell)
        return out

    def rollup(self, position):
        """New dict {key[position]: Cell} summing over the other key parts."""
        out = {}
        for key, cell in self.cells.items():
            k = key[position]
            if k not in out:
                out[k] = Cell()
            out[k].merge(cell)
        return out


def by_site_grade(emp, line):
    return (line_site(line), line_grade(line))


def by_month_site(emp, line):
    return (line_month(line), line_site(line))


def by_month_cc(emp, line):
    return (line_month(line), line_cc(line))


def by_week(emp, line):
    return (line_week(line),)


def by_agency_flag(emp, line):
    return ("AGENCY" if emp.agency else "DIRECT",)


def employee_summary(emp):
    """Tuple (lines, paid, overtime, night, first_day, last_day) for one employee."""
    paid = ot = nt = 0
    first = last = None
    for line in emp.lines:
        paid += line.paid
        ot += line.overtime
        nt += line.night
        if first is None or line.day < first:
            first = line.day
        if last is None or line.day > last:
            last = line.day
    return (len(emp.lines), paid, ot, nt, first, last)


def distinct_days(emp):
    return sorted(set(l.day for l in emp.lines))


def weekly_minutes(emp):
    """{week_commencing: paid minutes} for one employee."""
    out = {}
    for line in emp.lines:
        w = line_week(line)
        out[w] = out.get(w, 0) + line.paid
    return out


def sort_staff(staff, key="name"):
    if key == "gross":
        return sorted(staff, key=lambda e: (-e.gross, e.name))
    if key == "cost":
        return sorted(staff, key=lambda e: (-employer_cost(e), e.name))
    return sorted(staff, key=lambda e: e.name)
