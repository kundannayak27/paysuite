"""The hand-over file between absence and the pay run.

One line per paid-absence element:

    staff,period_start,element,hours,percent,pence,cc

sorted by staff number then element, with a trailer line ``TOTAL,<lines>,<pence>``. Payroll reads the
file, adds the pence to gross (they are NOT subject to the shift rules -- no overtime, no night
supplement) and prints the hours on the payslip.

The file is produced by ``build`` (text) and written by ``write_file`` when the period close job asks
for it. Re-running for a period gives byte-identical output unless the ledger changed.

Two adjustments:

* Holiday pay on the first period containing a bank holiday worked by a part-timer is NOT touched here;
  working a bank holiday is a pay-engine matter (double time, Christmas Day triple).
* Leavers: ``leaver_payout`` gives the pence for untaken leave at the final period. It is a separate
  line with element ``HLP`` (holiday pay on leaving), negative when the employee has overtaken.
"""

from paysuite.absence import abs_types, entitlement, summaries
from paysuite.absence.notices import hours_text, table
from paysuite.core.dates import day_text
from paysuite.tables import grades

LEAVER_ELEMENT = "HLP"


class Line(object):
    __slots__ = ("staff", "start", "element", "hours", "pct", "pence", "cc")

    def __init__(self, staff, start, element, hours, pct, pence, cc):
        self.staff = staff
        self.start = start
        self.element = element
        self.hours = hours
        self.pct = pct
        self.pence = pence
        self.cc = cc

    def text(self):
        return ",".join([self.staff, day_text(self.start), self.element, hours_text(self.hours),
                         str(self.pct), str(self.pence), self.cc])

    def key(self):
        return (self.staff, self.element, self.pct)


def lines_for(ledger, period_start):
    out = []
    for staff, code, element, hours, pct, pence in summaries.pay_period_effects(ledger, period_start):
        emp = ledger.employee(staff)
        out.append(Line(staff, period_start, element, hours, pct, pence, emp.cc or ""))
    return out


def leaver_payout(ledger, number, period_start):
    """A Line for leave owed/overtaken at leaving, or None.

    Only for a leaver whose last day falls inside the period starting ``period_start``. Valued at the
    grade's basic rate; hours (hundredths) times pence per hour, round half up, sign follows the hours.
    """
    emp = ledger.employee(number)
    if emp is None or emp.leave is None or emp.agency:
        return None
    first, last = period_start, period_start + summaries.PERIOD_DAYS - 1
    if not (first <= emp.leave <= last):
        return None
    hours = entitlement.untaken_hours_at_leaving(ledger, number)
    if hours == 0:
        return None
    rate = grades.GRADE_RATES.get(emp.grade)
    if rate is None:
        return None
    mag = summaries._round_half_up(abs(hours) * rate, 100)
    return Line(number, period_start, LEAVER_ELEMENT, hours, 100, mag if hours > 0 else -mag, emp.cc or "")


def build(ledger, period_start, with_leavers=True):
    """Text of the hand-over file for the period."""
    lines = lines_for(ledger, period_start)
    if with_leavers:
        for number in sorted(ledger.employees):
            extra = leaver_payout(ledger, number, period_start)
            if extra is not None:
                lines.append(extra)
    lines.sort(key=lambda ln: ln.key())
    body = [ln.text() for ln in lines]
    body.append("TOTAL,%d,%d" % (len(lines), sum(ln.pence for ln in lines)))
    return "\n".join(body) + "\n"


def write_file(ledger, period_start, path, with_leavers=True):
    """Write the file. Only ever called from the period-close job, never on import."""
    text = build(ledger, period_start, with_leavers)
    with open(path, "w") as fh:
        fh.write(text)
    return text.count("\n") - 1


def parse(text):
    """Read a hand-over file back: (list of tuples, trailer count, trailer pence).

    Raises ValueError when the trailer is missing or does not agree with the body -- the pay run
    refuses a file like that.
    """
    rows = []
    trailer = None
    for raw in text.splitlines():
        if not raw:
            continue
        parts = raw.split(",")
        if parts[0] == "TOTAL":
            trailer = (int(parts[1]), int(parts[2]))
            continue
        if len(parts) != 7:
            raise ValueError("bad line: %r" % raw)
        rows.append((parts[0], parts[1], parts[2], parts[3], int(parts[4]), int(parts[5]), parts[6]))
    if trailer is None:
        raise ValueError("no trailer")
    if trailer[0] != len(rows) or trailer[1] != sum(r[5] for r in rows):
        raise ValueError("trailer disagrees with body")
    return rows, trailer[0], trailer[1]


def by_cost_centre(lines):
    """Pence per cost centre for the period costing report. Lines without a cost centre go under '?'."""
    out = {}
    for ln in lines:
        key = ln.cc or "?"
        out[key] = out.get(key, 0) + ln.pence
    return out


def on_cost_pence(pence):
    """Employer on-cost on absence pay: 12 per cent, half up."""
    return summaries._round_half_up(pence * 12, 100)


def element_totals(lines):
    out = {}
    for ln in lines:
        out[ln.element] = out.get(ln.element, 0) + ln.pence
    return out


def describe_elements():
    """Element code and meaning for the payslip key."""
    rows = []
    for code in abs_types.all_codes():
        t = abs_types.get_type(code)
        rows.append((t.element, t.name))
    rows.append((LEAVER_ELEMENT, "Holiday pay on leaving"))
    return sorted(rows)

# ============================================================================================
# Year-end work
# (was yearend.py; moved here when the package was tidied)
# ============================================================================================
# Year-end work: leave statements, carry-over proposals, and the cost of leave not yet taken.
#
# The finance accrual (``liability``) is the money value of leave earned but not taken at a date:
#
#     hours left (hundredths) x basic hourly rate (pence) / 100, half up, then plus 12% employer on-cost
#
# Agency staff are left out (no paid leave). Employees with a negative balance contribute nothing -- the
# overdrawn hours are not netted off other people's.


ON_COST_PERCENT = 12


def statement(ledger, number, year):
    """Lines of the employee's year-end statement."""
    emp = ledger.employee(number)
    bal = entitlement.balance(ledger, number, year)
    ent = entitlement.year_entitlement(emp, year)
    first, last = entitlement.year_bounds(year)
    lines = [
        "Leave statement %d for %s %s (%s)" % (year, number, emp.name, emp.site),
        "  months in post         %d" % ent["months"],
        "  base entitlement       %s h" % hours_text(ent["base"]),
        "  bank holiday top-up    %s h" % hours_text(ent["topup"]),
        "  carried in             %s h" % hours_text(bal["carry"]),
        "  booked or taken        %s h" % hours_text(bal["held"]),
        "  left at %s     %s h" % (day_text(last), hours_text(bal["left"])),
    ]
    return lines


def carry_proposals(ledger, year):
    """For each employee with a positive balance at the end of ``year``: (number, left, proposed carry).

    The proposal is what would be carried if the manager approved it: capped at CARRY_CAP, and nothing for
    leavers or agency staff.
    """
    out = []
    for number in sorted(ledger.employees):
        emp = ledger.employees[number]
        if emp.agency or (emp.leave and emp.leave <= entitlement.year_bounds(year)[1]):
            continue
        bal = entitlement.balance(ledger, number, year)
        if bal["left"] > 0:
            out.append((number, bal["left"], min(bal["left"], entitlement.CARRY_CAP)))
    return out


def apply_proposals(ledger, year, approved_by, only=None):
    """Grant the proposed carry over into ``year + 1``. ``only`` limits it to those staff numbers.

    Returns the list of (number, hours granted).
    """
    done = []
    for number, left, proposed in carry_proposals(ledger, year):
        if only is not None and number not in only:
            continue
        got = entitlement.grant_carry_over(ledger, number, year + 1, proposed, approved_by)
        if got:
            done.append((number, got))
    return done


def liability(ledger, year):
    """Total pence of untaken leave across all non-agency staff, with on-cost. Also per-employee detail.

    Returns (total pence, [(number, hours100, pence)]).
    """
    rows = []
    total = 0
    for number in sorted(ledger.employees):
        emp = ledger.employees[number]
        if emp.agency:
            continue
        rate = grades.GRADE_RATES.get(emp.grade)
        if rate is None:
            continue
        left = entitlement.balance(ledger, number, year)["left"]
        if left <= 0:
            continue
        pence = summaries._round_half_up(left * rate, 100)
        pence += summaries._round_half_up(pence * ON_COST_PERCENT, 100)
        rows.append((number, left, pence))
        total += pence
    return total, rows


def liability_lines(ledger, year):
    total, rows = liability(ledger, year)
    body = [(n, hours_text(h), "%d.%02d" % divmod(p, 100)) for n, h, p in rows]
    lines = ["Untaken leave liability %d" % year]
    lines.extend(table(body, (8, 10, 12), ("Staff", "Hours", "GBP")))
    lines.append("TOTAL %d.%02d" % divmod(total, 100))
    return lines


def unused_by_site(ledger, year):
    """Hours left per site, descending."""
    out = {}
    for number, emp in ledger.employees.items():
        left = entitlement.balance(ledger, number, year)["left"]
        out[emp.site] = out.get(emp.site, 0) + max(left, 0)
    return sorted(out.items(), key=lambda kv: (-kv[1], kv[0]))


def period_of_year(year):
    """Pay periods that start in ``year``: list of (first, last) in order."""
    first, last = entitlement.year_bounds(year)
    start, _ = summaries.pay_period_for(first)
    if start < first:
        start += summaries.PERIOD_DAYS
    out = []
    while start <= last:
        out.append((start, start + summaries.PERIOD_DAYS - 1))
        start += summaries.PERIOD_DAYS
    return out
