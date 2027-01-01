"""Control checks that compare two pay runs.

The usual use is "this period against last period", run by the controller before a payroll is
released. Each run is a dict ``{staff number: EmployeePay}`` as left by the pay engine. All amounts
are pence; percentages are whole numbers worked with integer arithmetic.

The checks return ``Finding`` tuples (severity, check name, subject, text). Thresholds live in
``Limits`` so that a site can be given its own.
"""

from collections import namedtuple

from paysuite.audit.constants import SEV_FAIL, SEV_INFO, SEV_WARN, severity_name
from paysuite.tables import cost_centres, grades, sites

Finding = namedtuple("Finding", "severity check subject text")
Limits = namedtuple("Limits", "headcount_pct gross_pct person_pct person_min new_gross_max "
                              "overtime_pct site_pct")

# 20% on headcount, 15% on total gross, 40% on a person (ignoring moves under 50.00), 2,500.00 for a
# new starter's first period, 60% on overtime hours, 25% on any site's total.
DEFAULT_LIMITS = Limits(20, 15, 40, 5000, 250000, 60, 25)


# ---- small helpers -----------------------------------------------------------------------------------

def pct_change(old, new):
    """Whole-number percentage change from old to new, rounded away from zero; None if old is 0."""
    if old == 0:
        return None
    diff = (new - old) * 100
    if diff >= 0:
        return (diff + old // 2) // old
    return -((-diff + old // 2) // old)


def money(pence):
    sign = "-" if pence < 0 else ""
    pence = abs(pence)
    return "%s%d.%02d" % (sign, pence // 100, pence % 100)


def total_gross(run):
    return sum(e.gross for e in run.values())


def total_net(run):
    return sum(e.net for e in run.values())


def agency_split(run):
    """(direct gross, agency gross)."""
    direct = sum(e.gross for e in run.values() if not e.agency)
    agency = sum(e.gross for e in run.values() if e.agency)
    return direct, agency


def hours(emp):
    """(paid minutes, overtime minutes) over an employee's lines."""
    paid = 0
    over = 0
    for line in emp.lines:
        paid += line.paid
        over += line.overtime
    return paid, over


def run_hours(run):
    paid = 0
    over = 0
    for emp in run.values():
        p, o = hours(emp)
        paid += p
        over += o
    return paid, over


# ---- the checks --------------------------------------------------------------------------------------

def check_headcount(old, new, limits=DEFAULT_LIMITS):
    found = []
    change = pct_change(len(old), len(new))
    if change is not None and abs(change) > limits.headcount_pct:
        found.append(Finding(SEV_WARN, "headcount", "run", "%d -> %d people (%+d%%)" % (
            len(old), len(new), change)))
    return found


def check_totals(old, new, limits=DEFAULT_LIMITS):
    found = []
    change = pct_change(total_gross(old), total_gross(new))
    if change is not None and abs(change) > limits.gross_pct:
        found.append(Finding(SEV_WARN, "gross", "run", "total gross %s -> %s (%+d%%)" % (
            money(total_gross(old)), money(total_gross(new)), change)))
    old_direct, old_agency = agency_split(old)
    new_direct, new_agency = agency_split(new)
    ch = pct_change(old_agency, new_agency)
    if ch is not None and abs(ch) > 2 * limits.gross_pct:
        found.append(Finding(SEV_INFO, "agency-share", "run", "agency gross %s -> %s (%+d%%)" % (
            money(old_agency), money(new_agency), ch)))
    return found


def joiners_and_leavers(old, new):
    """(joined, left): sorted staff numbers present in only one run."""
    joined = sorted(set(new) - set(old))
    left = sorted(set(old) - set(new))
    return joined, left


def check_people(old, new, limits=DEFAULT_LIMITS):
    found = []
    joined, left = joiners_and_leavers(old, new)
    for name in joined:
        gross = new[name].gross
        if gross > limits.new_gross_max:
            found.append(Finding(SEV_WARN, "new-starter", name, "first-period gross %s is very high" % (
                money(gross))))
    for name in left:
        if old[name].gross >= limits.person_min * 20:
            found.append(Finding(SEV_INFO, "leaver", name, "last period gross was %s" % money(
                old[name].gross)))
    for name in sorted(set(old) & set(new)):
        before = old[name].gross
        after = new[name].gross
        if abs(after - before) < limits.person_min:
            continue
        change = pct_change(before, after)
        if change is None:
            found.append(Finding(SEV_WARN, "person-from-zero", name, "gross %s after nil" % money(after)))
        elif abs(change) > limits.person_pct:
            found.append(Finding(SEV_WARN, "person-swing", name, "gross %s -> %s (%+d%%)" % (
                money(before), money(after), change)))
    return found


def check_overtime(old, new, limits=DEFAULT_LIMITS):
    found = []
    _op, oo = run_hours(old)
    _np, no = run_hours(new)
    change = pct_change(oo, no)
    if change is not None and abs(change) > limits.overtime_pct:
        found.append(Finding(SEV_WARN, "overtime-hours", "run", "overtime %d -> %d minutes (%+d%%)" % (
            oo, no, change)))
    elif oo == 0 and no > 0:
        found.append(Finding(SEV_INFO, "overtime-hours", "run", "overtime appears (%d minutes)" % no))
    return found


def site_totals(run):
    out = {}
    for emp in run.values():
        for line in emp.lines:
            site = line.shift.site
            out[site] = out.get(site, 0) + line.total
    return out


def cc_totals(run):
    out = {}
    for emp in run.values():
        for line in emp.lines:
            cc = line.shift.cc
            out[cc] = out.get(cc, 0) + line.total
    return out


def check_sites(old, new, limits=DEFAULT_LIMITS):
    found = []
    a = site_totals(old)
    b = site_totals(new)
    for site in sorted(set(a) | set(b)):
        before = a.get(site, 0)
        after = b.get(site, 0)
        if site not in sites.SITE_NAMES:
            found.append(Finding(SEV_INFO, "site-unlisted", site, "not on the site list (%s)" % money(
                after)))
        change = pct_change(before, after)
        if change is None:
            if after:
                found.append(Finding(SEV_INFO, "site-new", site, "new this period: %s" % money(after)))
        elif abs(change) > limits.site_pct and abs(after - before) > limits.person_min:
            found.append(Finding(SEV_WARN, "site-swing", site, "%s -> %s (%+d%%)" % (
                money(before), money(after), change)))
    return found


def check_cost_centres(new):
    """Pay booked to codes that are not on the cost centre list (should be impossible; was not)."""
    found = []
    for cc, amount in sorted(cc_totals(new).items()):
        if cc not in cost_centres.COST_CENTRES:
            found.append(Finding(SEV_FAIL, "cost-centre", cc, "%s booked to unknown cost centre" % (
                money(amount))))
    return found


def check_grades(old, new):
    """People whose grade changed between runs. Informational; the change log should explain it."""
    found = []
    for name in sorted(set(old) & set(new)):
        g_old = old[name].grade
        g_new = new[name].grade
        if g_old and g_new and g_old != g_new:
            found.append(Finding(SEV_INFO, "grade-change", name, "%s -> %s" % (g_old, g_new)))
        if g_new and g_new not in grades.GRADE_RATES:
            found.append(Finding(SEV_FAIL, "grade-unknown", name, "grade %s has no rate" % g_new))
    return found


# ---- recomputing deductions --------------------------------------------------------------------------

PENSION_FLOOR = 24000
TAX_FREE = 48500
NI_FLOOR = 48000


def expected_deductions(gross, agency):
    """(pension, tax, ni) worked out afresh from a gross, in this module's own arithmetic.

    Agency staff have none taken here. Pension is half-up to the penny, tax is 20 pence in the pound
    on whole taxable pounds after pension, NI drops fractions of a penny.
    """
    if agency:
        return (0, 0, 0)
    pension = 0
    if gross > PENSION_FLOOR:
        pension = ((gross - PENSION_FLOOR) * 5 * 2 + 100) // 200
    taxable = gross - pension - TAX_FREE
    tax = (taxable // 100) * 20 if taxable > 0 else 0
    ni = (gross - NI_FLOOR) * 8 // 100 if gross > NI_FLOOR else 0
    return (pension, tax, ni)


def check_deductions(run):
    found = []
    for name in sorted(run):
        emp = run[name]
        want = expected_deductions(emp.gross, emp.agency)
        have = (emp.pension, emp.tax, emp.ni)
        if want != have:
            parts = []
            for label, w, h in zip(("pension", "tax", "ni"), want, have):
                if w != h:
                    parts.append("%s %s (expected %s)" % (label, money(h), money(w)))
            found.append(Finding(SEV_FAIL, "deductions", name, "; ".join(parts)))
        if emp.net < 0:
            found.append(Finding(SEV_FAIL, "negative-net", name, "net pay %s" % money(emp.net)))
    return found


def check_gross_adds_up(run):
    """Gross against the sum of line totals plus bonus."""
    found = []
    for name in sorted(run):
        emp = run[name]
        have = sum(line.total for line in emp.lines) + emp.bonus
        if have != emp.gross:
            found.append(Finding(SEV_FAIL, "gross-sum", name, "lines+bonus %s, gross %s" % (
                money(have), money(emp.gross))))
    return found


def check_duplicates(run):
    """Two people in one run with identical lines -- a double-keyed timesheet looks like this."""
    seen = {}
    for name in sorted(run):
        emp = run[name]
        if not emp.lines:
            continue
        key = tuple(sorted((l.shift.in_text, l.shift.out_text, l.shift.site) for l in emp.lines))
        seen.setdefault(key, []).append(name)
    found = []
    for names in seen.values():
        if len(names) > 1:
            found.append(Finding(SEV_WARN, "same-lines", ",".join(names),
                                 "%d people with identical clockings" % len(names)))
    return found


# ---- putting them together ---------------------------------------------------------------------------

def compare(old, new, limits=DEFAULT_LIMITS):
    """All the two-run checks plus the one-run checks on ``new``. Worst first."""
    found = []
    found.extend(check_headcount(old, new, limits))
    found.extend(check_totals(old, new, limits))
    found.extend(check_people(old, new, limits))
    found.extend(check_overtime(old, new, limits))
    found.extend(check_sites(old, new, limits))
    found.extend(check_grades(old, new))
    found.extend(check_cost_centres(new))
    found.extend(check_deductions(new))
    found.extend(check_gross_adds_up(new))
    found.extend(check_duplicates(new))
    found.sort(key=lambda f: (-f.severity, f.check, f.subject))
    return found


def verdict(findings):
    """'pass' with nothing worse than info, 'review' with warnings, 'stop' with any failure."""
    worst = max([f.severity for f in findings] or [SEV_INFO])
    if worst >= SEV_FAIL:
        return "stop"
    if worst >= SEV_WARN:
        return "review"
    return "pass"


def render(findings):
    if not findings:
        return ["no differences worth a look"]
    return ["%-5s %-16s %-14s %s" % (severity_name(f.severity), f.check, f.subject, f.text)
            for f in findings]


def movers(old, new, count=10):
    """Largest absolute gross movements among people in both runs: [(name, before, after)]."""
    rows = []
    for name in set(old) & set(new):
        rows.append((abs(new[name].gross - old[name].gross), name, old[name].gross, new[name].gross))
    rows.sort(key=lambda r: (-r[0], r[1]))
    return [(n, b, a) for _d, n, b, a in rows[:count]]


def summary_table(old, new):
    """Rows for a side-by-side summary: (label, old text, new text)."""
    op, oo = run_hours(old)
    np_, no = run_hours(new)
    od, oa = agency_split(old)
    nd, na = agency_split(new)
    return [
        ("people", str(len(old)), str(len(new))),
        ("paid hours", "%d.%02d" % (op // 60, op % 60 * 100 // 60), "%d.%02d" % (np_ // 60,
                                                                                 np_ % 60 * 100 // 60)),
        ("overtime minutes", str(oo), str(no)),
        ("gross", money(total_gross(old)), money(total_gross(new))),
        ("  direct", money(od), money(nd)),
        ("  agency", money(oa), money(na)),
        ("net", money(total_net(old)), money(total_net(new))),
    ]


# kept for the 2018 job that passed lists of EmployeePay instead of dicts
def compare_lists(old_list, new_list, limits=DEFAULT_LIMITS):
    return compare(dict((e.name, e) for e in old_list), dict((e.name, e) for e in new_list), limits)
