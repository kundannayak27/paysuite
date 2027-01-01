"""Average weekly earnings and the lower earnings limit (LEL) test.

An employee qualifies for SSP only if their average weekly earnings (AWE) over the *relevant period*
are at least the LEL for the tax year in which the PIW (or the first PIW of the chain) starts.

Relevant period (as we apply it)
  ends     on the last normal payday before the first day of the PIW (or chain)
  begins   the day after the last normal payday on or before the day 8 weeks (56 days) earlier
           than that end payday
AWE is total gross for paydays in the period divided by the number of weeks in it.  Monthly paid staff
use months * 12 / 52.

Fewer than 8 weeks of history (new starters): use what there is (method 'SHORT'); with no pay at all,
estimate from contracted hours at the grade rate (method 'CONTRACT') -- payroll then checks by hand,
see casework.needs_review.

2019 refactor: the loose functions of the 2014 version (average_weekly_earnings and friends) are
now thin wrappers over EarningsAssessor.  Their parameter lists were left alone because the month-end
job calls them positionally.
"""

from paysuite.ssp.dayutil import fmt_day, span
from paysuite.ssp.pence import div_half_up, pounds
from paysuite.ssp.rates import lel_weekly, lel_for_period, RELEVANT_WEEKS
from paysuite.tables.grades import GRADE_RATES

PAY_WEEKLY = "W"
PAY_FORTNIGHTLY = "F"
PAY_FOURWEEKLY = "K"
PAY_MONTHLY = "M"

PAY_KINDS = (PAY_WEEKLY, PAY_FORTNIGHTLY, PAY_FOURWEEKLY, PAY_MONTHLY)

METHOD_NORMAL = "NORMAL"
METHOD_SHORT = "SHORT"
METHOD_CONTRACT = "CONTRACT"
METHOD_NONE = "NONE"

STANDARD_HOURS_X10 = 375     # 37.5 contracted hours a week, held x10 to stay integer


class PayRecord(object):
    """One normal payday in the history.  gross is pence of earnings counted for SSP purposes
    (everything on which NI is due; SSP and company sick pay themselves are not included -- the
    feed strips them)."""

    __slots__ = ("employee", "payday", "gross", "kind")

    def __init__(self, employee, payday, gross, kind=PAY_FORTNIGHTLY):
        self.employee = employee
        self.payday = payday
        self.gross = gross
        self.kind = kind

    def __repr__(self):
        return "PayRecord(%s %s %s %s)" % (self.employee, fmt_day(self.payday), pounds(self.gross), self.kind)


class PayHistory(object):
    def __init__(self):
        self._rows = {}

    def add(self, employee, payday, gross, kind=PAY_FORTNIGHTLY):
        self._rows.setdefault(employee, []).append(PayRecord(employee, payday, gross, kind))
        self._rows[employee].sort(key=lambda r: r.payday)

    def add_record(self, rec):
        self.add(rec.employee, rec.payday, rec.gross, rec.kind)

    def for_employee(self, employee):
        return list(self._rows.get(employee, []))

    def employees(self):
        return sorted(self._rows)

    def last_before(self, employee, day):
        """Latest payday strictly before `day`, or None."""
        best = None
        for r in self._rows.get(employee, []):
            if r.payday < day:
                best = r
        return best

    def first_payday(self, employee):
        rows = self._rows.get(employee)
        if not rows:
            return None
        return rows[0].payday


class AweResult(object):
    def __init__(self):
        self.awe = 0               # pence per week
        self.method = METHOD_NONE
        self.period_first = None
        self.period_last = None
        self.total = 0
        self.paydays = 0
        self.weeks_x100 = 0        # weeks in the period x100 (integer)
        self.lel = 0
        self.passes = False
        self.shortfall = 0
        self.notes = []

    def summary(self):
        if self.period_first is None:
            per = "no pay history"
        else:
            per = "%s..%s" % (fmt_day(self.period_first), fmt_day(self.period_last))
        return "AWE %s (%s, %s) LEL %s -> %s" % (pounds(self.awe), self.method, per, pounds(self.lel),
                                                  self.passes and "pass" or "FAIL")


class EarningsAssessor(object):
    def __init__(self, history, grade_rates=None, weeks_back=RELEVANT_WEEKS):
        self.history = history
        self.rates = grade_rates if grade_rates is not None else GRADE_RATES
        self.weeks_back = weeks_back

    def relevant_period(self, employee, piw_first):
        """(period_first, period_last, rows) or None when the employee has no payday before piw_first."""
        end_rec = self.history.last_before(employee, piw_first)
        if end_rec is None:
            return None
        limit = end_rec.payday - 7 * self.weeks_back
        start_payday = None
        for r in self.history.for_employee(employee):
            if r.payday <= limit:
                start_payday = r.payday
        rows = []
        for r in self.history.for_employee(employee):
            if r.payday > end_rec.payday:
                break
            if start_payday is not None and r.payday <= start_payday:
                continue
            rows.append(r)
        if start_payday is None:
            first = rows[0].payday - _period_days(rows[0].kind) + 1 if rows else end_rec.payday
        else:
            first = start_payday + 1
        return first, end_rec.payday, rows

    def awe_for(self, employee, piw_first, grade=None, hours_x10=STANDARD_HOURS_X10):
        res = AweResult()
        res.lel = lel_weekly(piw_first)
        found = self.relevant_period(employee, piw_first)
        if found is None:
            return self._from_contract(res, grade, hours_x10)
        first, last, rows = found
        res.period_first, res.period_last = first, last
        res.paydays = len(rows)
        res.total = sum([r.gross for r in rows])
        kinds = set([r.kind for r in rows])
        if kinds == set([PAY_MONTHLY]):
            # months * 12 / 52 weeks
            res.weeks_x100 = div_half_up(len(rows) * 12 * 100, 52)
        else:
            res.weeks_x100 = div_half_up(span(first, last) * 100, 7)
        if res.weeks_x100 <= 0:
            return self._from_contract(res, grade, hours_x10)
        res.awe = div_half_up(res.total * 100, res.weeks_x100)
        if res.weeks_x100 < self.weeks_back * 100 - 50:
            res.method = METHOD_SHORT
            res.notes.append("less than %d weeks of pay history" % self.weeks_back)
        else:
            res.method = METHOD_NORMAL
        self._finish(res)
        return res

    def _from_contract(self, res, grade, hours_x10):
        if grade is None or grade not in self.rates:
            res.method = METHOD_NONE
            res.notes.append("no pay history and no grade to estimate from")
            res.passes = False
            return res
        res.method = METHOD_CONTRACT
        res.awe = div_half_up(self.rates[grade] * hours_x10, 10)
        res.notes.append("estimated from %s rate x %s hours" % (grade, hours_x10 / 10.0))
        self._finish(res)
        return res

    def _finish(self, res):
        res.passes = res.awe >= res.lel
        res.shortfall = 0 if res.passes else res.lel - res.awe


def _period_days(kind):
    return {PAY_WEEKLY: 7, PAY_FORTNIGHTLY: 14, PAY_FOURWEEKLY: 28, PAY_MONTHLY: 30}[kind]


def monthly_paid_check(total_month_pence, piw_first):
    """Quick LEL check for one month's pay against the monthly limit (reports.lel_review)."""
    return total_month_pence >= lel_for_period(piw_first, "M")


# --- 2014 interface, now wrappers --------------------------------------------------------------

def average_weekly_earnings(history, employee, piw_first, grade=None, hours_x10=STANDARD_HOURS_X10,
                            weeks_back=RELEVANT_WEEKS, rates=None):
    """Returns the pence figure only.  Use EarningsAssessor.awe_for for the full result."""
    assessor = EarningsAssessor(history, rates, weeks_back)
    return assessor.awe_for(employee, piw_first, grade, hours_x10).awe


def passes_lel(history, employee, piw_first, grade=None):
    assessor = EarningsAssessor(history)
    return assessor.awe_for(employee, piw_first, grade).passes


def lel_text(piw_first):
    return "LEL %s a week" % pounds(lel_weekly(piw_first))


def explain(res):
    """A few lines for the case file."""
    out = [res.summary()]
    if res.paydays:
        out.append("  %d payday(s), total %s over %d.%02d weeks" % (res.paydays, pounds(res.total),
                                                                   res.weeks_x100 // 100,
                                                                   res.weeks_x100 % 100))
    for n in res.notes:
        out.append("  note: " + n)
    if not res.passes and res.method != METHOD_NONE:
        out.append("  short of the LEL by %s" % pounds(res.shortfall))
    return out
