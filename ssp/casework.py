"""Puts the pieces together for one employee: absences in, cases out.

A *case* is one linked chain of PIWs (or one short spell that never became a PIW).  assess_employee()
does, in order:

    1. merge the employee's sickness absences into spells (incapacity.build_spells)
    2. cut spells off at the leaving date, if HR has one
    3. link the PIWs into chains (linking.link_spells)
    4. for each chain: work out AWE and the LEL test at the chain's first day (earnings)
    5. run the chain: waiting days, rates, 28 weeks (entitlement.run_chain)
    6. layer company sick pay (schemes)
    7. note anything the clerk should look at by hand (needs_review)

Nothing is posted anywhere from here; ledger.post_case() does that when the clerk says so.

The signature of assess_employee is long because the month-end job passes everything positionally;
use assess_all() with a loader.Feeds unless you are in that job.
"""

from paysuite.ssp import entitlement as ent
from paysuite.ssp import fitnotes, forms, incapacity, linking, schemes
from paysuite.ssp.dayutil import span
from paysuite.ssp.earnings import EarningsAssessor, METHOD_CONTRACT, METHOD_SHORT, METHOD_NONE
from paysuite.ssp.patterns import PatternSource
from paysuite.ssp.rates import is_agency, rate_change_between, check_covers


class Case(object):
    def __init__(self, employee, kind):
        self.employee = employee
        self.kind = kind                    # 'CHAIN' or 'SHORT'
        self.grade = None
        self.cc = None
        self.site = None
        self.chain = None
        self.spells = []
        self.first_day = 0
        self.last_day = 0
        self.total_days = 0
        self.is_piw = False
        self.is_short = False
        self.agency = False
        self.awe = None
        self.results = []                   # DayResult, all spells in order
        self.results_by_spell = {}
        self.ssp_pence = 0
        self.paid_days = 0
        self.waiting_served = 0
        self.weeks_used = 0.0
        self.last_paid = None
        self.disq_days = []
        self.disq_reason = None
        self.rate_changed = False
        self.leaving_day = None
        self.end_reason = "NOTHING"
        self.company_days = []
        self.company_pence = 0
        self.company_desc = ""
        self.review = []
        self.cover = "SELF"

    @property
    def total_pence(self):
        return self.ssp_pence + self.company_pence

    def key(self):
        return (self.first_day, self.employee)

    def weekly(self):
        """[(monday, days, ssp_pence)] from the day results."""
        return ent.weekly_totals(self.results)

    def lines(self):
        out = []
        out.append("%s  %s  grade %s  cc %s  %s" % (self.employee, self.kind, self.grade or "-",
                                                    self.cc or "-", self.end_reason))
        out.append("  %d day(s) from %s" % (self.total_days, forms.fmt_day(self.first_day)))
        if self.awe is not None:
            out.append("  " + self.awe.summary())
        if self.kind == "CHAIN":
            out.append("  waiting %d, paid %d day(s), SSP %s, %.1f/%d weeks" % (
                self.waiting_served, self.paid_days, forms.pounds(self.ssp_pence), self.weeks_used,
                forms.MAX_WEEKS))
        if self.company_days:
            out.append("  company: %s -> %s" % (self.company_desc, forms.pounds(self.company_pence)))
        for r in self.review:
            out.append("  CHECK: " + r)
        return out

    def __repr__(self):
        return "<Case %s %s %s>" % (self.employee, self.kind, forms.fmt_day(self.first_day))


def _crop_to_leaving(spells, leaving_day):
    """Drop days after leaving_day.  Returns (new_spells, cropped_flag)."""
    out = []
    cropped = False
    for sp in spells:
        if sp.first > leaving_day:
            cropped = True
            continue
        if sp.last > leaving_day:
            t = incapacity.trim_to(sp, sp.first, leaving_day)
            t.open_ended = False
            out.append(t)
            cropped = True
        else:
            out.append(sp)
    return out, cropped


def needs_review(case, fit_book=None):
    """List of short phrases for the clerk.  Empty means the case can go straight to posting."""
    why = []
    if case.awe is not None and case.awe.method in (METHOD_CONTRACT, METHOD_SHORT, METHOD_NONE):
        why.append("AWE by %s method" % case.awe.method.lower())
    if case.agency:
        why.append("agency worker -- paid by agency")
    if case.cover in ("GAP", "MISSING", "EXPIRING"):
        why.append("fit note %s" % case.cover.lower())
    if case.disq_days:
        why.append("%d day(s) disqualified (%s)" % (len(case.disq_days), case.disq_reason))
    if case.end_reason == "EXHAUSTED":
        why.append("28 weeks used -- SSP1 due")
    if case.chain is not None and case.chain.is_linked():
        why.append("linked chain of %d PIWs" % len(case.chain.spells))
    if fit_book is not None:
        for sp in case.spells:
            missing = fitnotes.check_refs(sp, fit_book)
            if missing:
                why.append("fit note ref(s) not on file: %s" % ",".join(missing))
    return why


def _worst_cover(spells, fit_book, as_of):
    rank = ["SELF", "COVERED", "EXPIRING", "GAP", "MISSING"]
    worst = "SELF"
    for sp in spells:
        st = fitnotes.spell_cover_status(sp, fit_book, as_of)
        if rank.index(st) > rank.index(worst):
            worst = st
    return worst


def assess_employee(employee, absences, pattern_book, history, hire_day, leaving_day, fit_book, usage,
                    as_of, shifts=None, hours_x10=375, all_absences=None):
    """Cases for one employee, in date order.

    absences      this employee's absence rows (any reasons)
    all_absences  everyone's rows, only used to find overlapping non-SSP absences; default `absences`
    """
    if all_absences is None:
        all_absences = absences
    spell_map = incapacity.build_spells(absences, as_of)
    spells = spell_map.get(employee, [])
    cases = []
    if not spells:
        return cases
    if leaving_day is not None:
        spells, _cropped = _crop_to_leaving(spells, leaving_day)
    check_covers(spells[0].first, spells[-1].last)
    patterns = PatternSource(pattern_book, {employee: shifts} if shifts else None)
    assessor = EarningsAssessor(history)
    piws = [s for s in spells if s.is_piw()]
    chains = linking.link_spells(piws)
    for sp in spells:
        if sp.is_piw():
            continue
        c = Case(employee, "SHORT")
        c.spells = [sp]
        c.grade, c.cc, c.site = sp.grade, sp.cc, sp.site
        c.first_day, c.last_day = sp.first, sp.last
        c.total_days = sp.length()
        c.is_short = True
        c.end_reason = "SHORT"
        cases.append(c)
    for ch in chains:
        c = Case(employee, "CHAIN")
        c.chain = ch
        c.spells = list(ch.spells)
        c.grade = ch.spells[-1].grade
        c.cc = ch.spells[-1].cc
        c.site = ch.spells[-1].site
        c.first_day, c.last_day = ch.first, ch.last
        c.total_days = sum([s.length() for s in ch.spells])
        c.is_piw = True
        c.agency = is_agency(employee)
        c.rate_changed = rate_change_between(ch.first, ch.last)
        c.leaving_day = leaving_day if (leaving_day is not None and leaving_day <= ch.last + 1) else None
        c.awe = assessor.awe_for(employee, ch.first, c.grade, hours_x10)
        disq = {}
        for sp in ch.spells:
            days, why = incapacity.disqualified_days(sp, all_absences, as_of)
            if days:
                disq[id(sp)] = why
                c.disq_days.extend(days)
                c.disq_reason = why[days[0]]
        c.results_by_spell = ent.run_chain(ch, patterns, c.awe, disq, c.agency)
        for sp in ch.spells:
            c.results.extend(c.results_by_spell[id(sp)])
        c.ssp_pence = ch.paid_pence
        c.paid_days = ch.paid_days
        c.waiting_served = ch.waiting_served
        c.weeks_used = ch.weeks_used()
        c.last_paid = ent.last_paid_day(c.results)
        c.end_reason = ent.end_reason(ch, c.results_by_spell, as_of)
        c.cover = _worst_cover(ch.spells, fit_book, as_of) if fit_book is not None else "SELF"
        _layer_company(c, hire_day, usage)
        c.review = needs_review(c, fit_book)
        cases.append(c)
    cases.sort(key=lambda x: x.key())
    return cases


def _layer_company(case, hire_day, usage):
    e = schemes.entitlement_for(case.employee, case.grade, hire_day, case.first_day)
    case.company_desc = schemes.describe(e)
    for sp in case.spells:
        days = schemes.layer_company_pay(case.results_by_spell[id(sp)], e, case.grade, usage,
                                         case.employee)
        case.company_days.extend(days)
    case.company_pence = schemes.total_company(case.company_days)


def assess_all(feeds, as_of, shifts_by_emp=None, usage=None):
    """Cases for everyone in a loader.Feeds, ordered by first day then employee."""
    if usage is None:
        usage = schemes.SchemeUsage()
    by_emp = {}
    for a in feeds.absences:
        by_emp.setdefault(a.employee, []).append(a)
    cases = []
    for emp in sorted(by_emp):
        shifts = (shifts_by_emp or {}).get(emp)
        cases.extend(assess_employee(emp, by_emp[emp], feeds.patterns, feeds.history,
                                     feeds.hire_day(emp), feeds.leaving_day(emp), feeds.fitnotes, usage,
                                     as_of, shifts, 375, feeds.absences))
    cases.sort(key=lambda c: c.key())
    return cases


def cases_needing_forms(cases):
    """[(case, reason)] for cases that need an SSP1 of some kind."""
    out = []
    for c in cases:
        r = forms.which_reason(c)
        if r is not None:
            out.append((c, r))
    return out


def totals(cases):
    """(ssp_pence, company_pence, paid_days) across cases."""
    s = c = d = 0
    for case in cases:
        s += case.ssp_pence
        c += case.company_pence
        d += case.paid_days
    return s, c, d


def find_case(cases, employee, day):
    for c in cases:
        if c.employee == employee and c.first_day <= day <= c.last_day:
            return c
    return None


def days_between_cases(a, b):
    return span(a.last_day + 1, b.first_day - 1)
