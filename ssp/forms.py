"""Statements and forms printed from SSP claims, as plain text.

SSP1       sent to the employee when SSP stops, or when we decide none is due (HMRC form SSP1; ours is
           the text version agreed with HR in 2014, which they paste into the letter template)
SSP1(L)    leaver's statement: an employee who leaves while still in a PIW and who has not used up the
           28 weeks is told what SSP was paid and that they may claim ESA / benefits from the day we stop
statement  one pay week's SSP and company sick pay, for the payslip message area

Everything returns a list of lines; nothing is written until write_forms() is called.
"""

from paysuite.ssp.dayutil import fmt_uk, fmt_long, fmt_day
from paysuite.ssp.pence import gbp, pounds
from paysuite.ssp.rates import MAX_WEEKS, WAITING_DAYS, lel_weekly, weekly_rate

WIDTH = 70

RATE_CHANGE_NOTE = ("The weekly rate of SSP changed on 6 April during your claim. Days on or after that "
                    "date are paid at the new rate.")

# reason code -> (heading, body paragraphs).  Paragraphs are %-formatted with the dict from
# _fields().  Keep the wording in step with the HR letter pack.
REASONS = {
    "EXH": (
        "Your Statutory Sick Pay has ended",
        [
            "We have paid you Statutory Sick Pay (SSP) for the maximum of %(max_weeks)d weeks that the law "
            "allows. Your last day of SSP was %(last_paid_long)s.",
            "You may be able to claim Employment and Support Allowance. Take this form to your local "
            "Jobcentre Plus office, or quote the reference below when you call them.",
        ],
    ),
    "LEL": (
        "We cannot pay you Statutory Sick Pay",
        [
            "Your average weekly earnings in the eight weeks before your illness began were %(awe)s, "
            "which is less than the lower earnings limit of %(lel)s a week that applied on %(piw_first)s.",
            "You may be able to claim Employment and Support Allowance or Universal Credit. Take this "
            "form with you when you apply.",
        ],
    ),
    "LEAVER": (
        "Statement for an employee who has left",
        [
            "Your employment with us ended on %(left_long)s while you were still unfit for work. We paid "
            "you SSP for %(paid_days)d day(s) and you had used %(weeks_used)s of the %(max_weeks)d weeks.",
            "SSP stops on the day your employment ends. If you are still unable to work you may be able "
            "to claim Employment and Support Allowance.",
        ],
    ),
    "DISQ": (
        "We cannot pay you Statutory Sick Pay for these days",
        [
            "Some of the days you were unfit for work overlap with a period for which SSP is not payable "
            "(%(disq_reason)s).",
        ],
    ),
    "SHORT": (
        "Your absence was too short for Statutory Sick Pay",
        [
            "SSP is only payable when you are unfit for work for four or more days in a row. Your "
            "absence from %(piw_first)s lasted %(days)d day(s).",
        ],
    ),
}

DISQ_TEXT = {
    "MAT": "maternity",
    "PAT": "paternity",
    "ADOP": "adoption leave",
    "CUST": "being in custody",
    "STRK": "a strike",
}


class FormNumbers(object):
    """Serial numbers 'SSP1-2016-0042' (counter per calendar year, in memory only; the payroll clerk
    keeps the real register in a spreadsheet and keys the next number to start from)."""

    def __init__(self, first=1):
        self._next = {}
        self._first = first

    def take(self, prefix, year):
        key = (prefix, year)
        n = self._next.get(key, self._first)
        self._next[key] = n + 1
        return "%s-%d-%04d" % (prefix, year, n)


def wrap(text, width=WIDTH, indent=""):
    words = text.split()
    lines = []
    cur = indent
    for w in words:
        if len(cur) + len(w) + (0 if cur == indent else 1) > width and cur != indent:
            lines.append(cur)
            cur = indent + w
        else:
            cur = cur + ("" if cur == indent else " ") + w
    if cur.strip():
        lines.append(cur)
    return lines


def _fields(case):
    """Dictionary for the %-formatting.  `case` is a casework.Case (or anything with the same
    attributes)."""
    f = {}
    f["max_weeks"] = MAX_WEEKS
    f["employee"] = case.employee
    f["awe"] = gbp(case.awe.awe) if case.awe is not None else "n/a"
    f["lel"] = gbp(case.awe.lel) if case.awe is not None else "n/a"
    f["piw_first"] = fmt_uk(case.first_day)
    f["days"] = case.total_days
    f["last_paid_long"] = fmt_long(case.last_paid) if case.last_paid else "n/a"
    f["left_long"] = fmt_long(case.leaving_day) if getattr(case, "leaving_day", None) else "n/a"
    f["paid_days"] = case.paid_days
    f["weeks_used"] = "%.1f" % case.weeks_used
    f["disq_reason"] = DISQ_TEXT.get(getattr(case, "disq_reason", None), "another reason")
    return f


def render_ssp1(case, serial, issue_day, reason):
    """SSP1 as lines.  reason is a key of REASONS."""
    if reason not in REASONS:
        raise KeyError("no SSP1 wording for reason %r" % reason)
    heading, paras = REASONS[reason]
    f = _fields(case)
    lines = []
    lines.append("=" * WIDTH)
    lines.append("SSP1  %s" % serial)
    lines.append("Date of issue: %s" % fmt_uk(issue_day))
    lines.append("Employee: %s     Grade: %s     Cost centre: %s" % (case.employee, case.grade or "-",
                                                                      case.cc or "-"))
    lines.append("-" * WIDTH)
    lines.append(heading.upper())
    lines.append("")
    for p in paras:
        lines.extend(wrap(p % f))
        lines.append("")
    if case.rate_changed:
        lines.extend(wrap(RATE_CHANGE_NOTE))
        lines.append("")
    if case.paid_days:
        lines.append("SSP paid: %d day(s), %s" % (case.paid_days, gbp(case.ssp_pence)))
    lines.append("Waiting days served: %d of %d" % (case.waiting_served, WAITING_DAYS))
    lines.append("Entitlement used: %s of %d weeks" % (f["weeks_used"], MAX_WEEKS))
    lines.append("")
    lines.extend(wrap("Keep this form safe. If you need another copy, quote the reference %s." % serial))
    lines.append("=" * WIDTH)
    return lines


def render_leaver(case, serial, issue_day):
    """SSP1(L): same layout, different heading and a block of dates."""
    lines = render_ssp1(case, serial.replace("SSP1", "SSP1L"), issue_day, "LEAVER")
    extra = []
    extra.append("First day of this period of sickness: %s" % fmt_uk(case.first_day))
    if case.last_paid:
        extra.append("Last day for which SSP was paid:   %s" % fmt_uk(case.last_paid))
    if getattr(case, "leaving_day", None):
        extra.append("Last day of employment:            %s" % fmt_uk(case.leaving_day))
    # splice in before the closing rule
    return lines[:-1] + extra + lines[-1:]


def which_reason(case):
    """Which SSP1 (if any) the case needs -- None means no form is due yet."""
    if case.end_reason == "EXHAUSTED":
        return "EXH"
    if case.end_reason == "NOT_ELIGIBLE":
        return "LEL"
    if case.disq_days and not case.paid_days:
        return "DISQ"
    if case.is_short and case.total_days and not case.is_piw:
        return "SHORT"
    if getattr(case, "leaving_day", None) and case.end_reason in ("ONGOING", "ENDED"):
        return "LEAVER"
    return None


def render_statement(employee, week_start, days, ssp_pence, company_pence, rate, note=""):
    """Payslip message for one pay week."""
    out = []
    out.append("SSP week commencing %s (%s)" % (fmt_uk(week_start), employee))
    out.append("  %d day(s) at up to %s/day" % (days, gbp(rate)))
    out.append("  Statutory sick pay   %10s" % pounds(ssp_pence))
    if company_pence:
        out.append("  Company sick pay     %10s" % pounds(company_pence))
        out.append("  Total sick pay       %10s" % pounds(ssp_pence + company_pence))
    if note:
        out.extend(wrap(note, indent="  "))
    return out


def write_forms(path, forms):
    """Write the forms (list of line lists) to a text file, form-feed between them.  Only called by the
    month-end job; importing this module never writes anything."""
    fh = open(path, "w")
    try:
        for i, lines in enumerate(forms):
            if i:
                fh.write("\f")
            fh.write("\n".join(lines))
            fh.write("\n")
    finally:
        fh.close()
    return len(forms)


def lel_line(day):
    return "LEL on %s: %s a week; SSP rate %s a week" % (fmt_day(day), gbp(lel_weekly(day)),
                                                          gbp(weekly_rate(day)))
