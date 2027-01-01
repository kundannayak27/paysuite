"""Starter checklists and leaver forms, as text.

Everything here produces plain text for the clerk to print (or paste into the gateway's
online form on the days the software route is down).  No XML: the electronic versions of the
same facts are in fps_builder.

The forms are laid out in fixed width columns because they were once printed onto pre-printed
stationery; the layout survives although the stationery is gone.
"""

from paysuite.core.dates import day_text
from paysuite.returns.fields import check, normalise_nino, pence_text
from paysuite.returns import studentloan, taxcodes


WIDTH = 72

STARTER_STATEMENTS = {
    "A": "This is my first job since last 6 April and I have not been receiving taxable "
         "Jobseeker's Allowance, Employment and Support Allowance or taxable occupational or "
         "state pension or benefits.",
    "B": "This is now my only job but since last 6 April I have had another job, or have "
         "received taxable benefits.",
    "C": "As well as my new job I have another job or receive a state or occupational pension.",
}


class StarterProblem(Exception):
    pass


def _rule(char="-"):
    return char * WIDTH


def _row(label, value, label_width=24):
    return "%-*s %s" % (label_width, label + ":", value)


def starter_checklist(emp, start_day, p45_seen=False):
    """Checklist printed for the new starter's file.  ``emp`` is a mapping of what we know.

    Returns (text, problems) where problems is a list of what is missing.
    """
    problems = []
    nino = normalise_nino(emp.get("nino"))
    if nino:
        msg = check("nino", nino)
        if msg:
            problems.append("NINO: " + msg)
    else:
        problems.append("NINO not supplied: collect gender, birth date and address instead")
    for key, label in (("forename", "forename"), ("surname", "surname")):
        if not emp.get(key):
            problems.append("%s missing" % label)
    if not p45_seen and not emp.get("starter_statement"):
        problems.append("neither P45 nor starter statement on file")
    lines = [_rule("="), "NEW STARTER CHECKLIST".center(WIDTH), _rule("=")]
    lines.append(_row("Staff number", emp.get("payroll_id", "?")))
    lines.append(_row("Name", ("%s %s" % (emp.get("forename", ""), emp.get("surname", ""))).strip()))
    lines.append(_row("Start date", day_text(start_day)))
    lines.append(_row("NINO", nino or "NOT KNOWN"))
    lines.append(_row("P45 received", "yes" if p45_seen else "no"))
    st = emp.get("starter_statement")
    lines.append(_row("Starter statement", st or "none"))
    if st in STARTER_STATEMENTS:
        lines.extend(_wrap("    " + STARTER_STATEMENTS[st], WIDTH))
    code = emp.get("tax_code")
    if not code and st:
        try:
            code = taxcodes.default_code_for_starter(st).code_text()
        except ValueError:
            problems.append("starter statement %r not A, B or C" % st)
    lines.append(_row("Tax code to use", code or "not decided"))
    loans = emp.get("student_plans") or []
    lines.append(_row("Student loan", ",".join(loans) if loans else "none declared"))
    lines.append(_rule())
    if problems:
        lines.append("OUTSTANDING:")
        for p in problems:
            lines.append("  * " + p)
    else:
        lines.append("Complete.")
    return "\n".join(lines) + "\n", problems


def _wrap(text, width):
    words = text.split(" ")
    lines, cur = [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur.strip():
            lines.append(cur.rstrip())
            cur = "    "
        cur += w + " "
    if cur.strip():
        lines.append(cur.rstrip())
    return lines


def starter_dates_ok(emp, start_day, first_pay_day):
    """The starter date must not be after the first payment date, and not absurdly before."""
    if first_pay_day < start_day:
        return False, "first pay date is before the start date"
    if first_pay_day - start_day > 60:
        return False, "first payment more than 60 days after start: check the start date"
    return True, None


# --- leavers ----------------------------------------------------------------------------------

def leaver_figures_text(name, ytd):
    """P45 part 1 style block: pay and tax to date in this employment."""
    lines = []
    lines.append(_row("Total pay to date", pence_text(ytd.get("pay", 0))))
    lines.append(_row("Total tax to date", pence_text(ytd.get("tax", 0))))
    if ytd.get("prev_pay") or ytd.get("prev_tax"):
        lines.append(_row("Pay in previous job", pence_text(ytd.get("prev_pay", 0))))
        lines.append(_row("Tax in previous job", pence_text(ytd.get("prev_tax", 0))))
    return lines


def leaver_form(emp, leave_day, employer, ytd, tax_year_label):
    """Text of the leaver's certificate (what used to be P45 parts 1A, 2 and 3 on one page)."""
    nino = normalise_nino(emp.get("nino")) or "NOT KNOWN"
    code = emp.get("tax_code") or taxcodes.EMERGENCY_CODE
    try:
        parsed = taxcodes.parse_code(code)
        basis = "W1/M1" if not parsed.cumulative else "cumulative"
        code_text = parsed.code_text()
    except ValueError:
        basis, code_text = "unknown", code
    out = [_rule("="), "LEAVER'S DETAILS (P45)".center(WIDTH), _rule("=")]
    out.append(_row("Employer", employer.get("name", "")))
    out.append(_row("PAYE reference", employer.get("paye_ref", "")))
    out.append(_row("Employee", ("%s %s" % (emp.get("forename", ""), emp.get("surname", ""))).strip()))
    out.append(_row("NINO", nino))
    out.append(_row("Leaving date", day_text(leave_day)))
    out.append(_row("Tax code at leaving", "%s (%s)" % (code_text, basis)))
    out.append(_row("Tax year", tax_year_label))
    out.extend(leaver_figures_text(emp.get("surname", ""), ytd))
    plans = emp.get("student_plans") or []
    if plans:
        out.append(_row("Student loan", "deductions being made, plan %s" % ",".join(plans)))
    out.append(_rule())
    out.append("Give parts 2 and 3 to the employee. Keep part 1A.")
    return "\n".join(out) + "\n"


def leaver_check(emp, leave_day, last_pay_day, final_pay_made=True):
    """Problems to clear before a leaver goes on an FPS.  Returns a list of strings."""
    problems = []
    start = emp.get("start_day")
    if start is not None and leave_day < start:
        problems.append("leaving date is before the start date")
    if last_pay_day is not None and last_pay_day < leave_day - 7:
        problems.append("no payment in the week before leaving: is the last pay run missing?")
    if last_pay_day is not None and last_pay_day > leave_day + 60:
        problems.append("payment %d days after leaving: use 'pay after leaving'" % (last_pay_day - leave_day))
    if not final_pay_made:
        problems.append("final payment not yet made; the leaver flag goes on the FPS that pays it")
    return problems


def pay_after_leaving_note(emp, leave_day, pay_day):
    """If paid after leaving, which tax code treatment applies."""
    if pay_day <= leave_day:
        return None
    code = emp.get("tax_code") or ""
    if code.upper().startswith("0T") or code.upper() == "BR":
        return "pay after leaving: keep code %s" % code
    # payments after leaving are taxed on 0T unless a P45 was issued with a different code
    if emp.get("p45_issued"):
        return "pay after leaving: P45 issued, tax on 0T cumulative"
    return "pay after leaving: tax on 0T week 1/month 1"


# --- old style: P46 (a form used until 2013), kept because the archive reports print it -----

def p46_line(emp):
    # TODO: nobody remembers whether the archive report wants the statement letter or the word
    st = emp.get("starter_statement") or "-"
    return "P46 %-8s %-20s %s" % (emp.get("payroll_id", ""), emp.get("surname", "")[:20], st)


# ======================================================================
# (formerly notices.py)
# Notices that change what we deduct: tax code notices and student loan start/stop notices.
#
# HMRC send these; we record them against the employee and apply them from the next payment.
# A notice is a dict:
#
#     {"kind": "P6" | "P9" | "SL1" | "SL2" | "NOT", "staff": "E1234", "received": <day>,
#      "effective": <day>, "tax_code": "...", "plan": "2", "ref": "..."}
#
# ``kind`` letters are the old form numbers and are kept because the helpdesk still say them.
#   P6   code for a new employee (replaces the starter default)
#   P9   change to code part way through the year
#   SL1  start student loan deductions
#   SL2  stop student loan deductions
#   NOT  free text note, nothing to apply
#
# Nothing is persisted here.  ``apply_notices`` returns the changes; the master file is updated
# by whoever calls it.
# ======================================================================

KINDS = ("P6", "P9", "SL1", "SL2", "NOT")


class NoticeError(ValueError):
    pass


def validate_notice(n):
    """Raise NoticeError if the notice cannot be applied."""
    if n.get("kind") not in KINDS:
        raise NoticeError("unknown notice kind %r" % n.get("kind"))
    if not n.get("staff"):
        raise NoticeError("no staff number")
    if n.get("effective") is None:
        raise NoticeError("no effective date")
    if n["kind"] in ("P6", "P9"):
        try:
            taxcodes.parse_code(n.get("tax_code"))
        except ValueError as exc:
            raise NoticeError("bad code on %s: %s" % (n["kind"], exc))
    if n["kind"] in ("SL1", "SL2"):
        try:
            plan = studentloan.plan_from_flag(n.get("plan"))
        except studentloan.PlanError as exc:
            raise NoticeError(str(exc))
        if plan is None:
            raise NoticeError("%s needs a plan" % n["kind"])
    return True


def sort_notices(notices):
    """Order to apply: by effective date, then by receipt, then SL2 before SL1 (a stop and a start
    on the same day means the new plan wins)."""
    rank = {"P6": 0, "P9": 1, "SL2": 2, "SL1": 3, "NOT": 4}
    return sorted(notices, key=lambda n: (n["effective"], n.get("received", 0), rank.get(n["kind"], 9)))


def apply_notices(master, notices, as_of_day):
    """Apply notices effective on or before ``as_of_day`` to a master {staff: EmployeeRecord}.

    Returns (changes, rejected): a list of text lines and a list of (notice, reason).
    """
    changes, rejected = [], []
    for n in sort_notices(notices):
        if n["effective"] > as_of_day:
            continue
        try:
            validate_notice(n)
        except NoticeError as exc:
            rejected.append((n, str(exc)))
            continue
        rec = master.get(n["staff"])
        if rec is None:
            rejected.append((n, "no such employee"))
            continue
        kind = n["kind"]
        if kind in ("P6", "P9"):
            old = rec.tax_code
            if not taxcodes.code_changed(old, n["tax_code"]):
                continue
            rec.tax_code = taxcodes.parse_code(n["tax_code"]).code_text() + \
                ("" if taxcodes.parse_code(n["tax_code"]).cumulative else " W1")
            changes.append("%s %s: code %s -> %s from %s" % (
                kind, n["staff"], old, rec.tax_code, day_text(n["effective"])))
        elif kind == "SL1":
            plan = studentloan.plan_from_flag(n["plan"])
            if plan not in rec.student_plans:
                rec.student_plans.append(plan)
                changes.append("SL1 %s: start plan %s" % (n["staff"], plan))
        elif kind == "SL2":
            plan = studentloan.plan_from_flag(n["plan"])
            if plan in rec.student_plans:
                rec.student_plans.remove(plan)
                changes.append("SL2 %s: stop plan %s" % (n["staff"], plan))
    return changes, rejected


def summarise_rejects(rejected):
    lines = []
    for n, reason in rejected:
        lines.append("%s %s (%s): %s" % (n.get("kind"), n.get("staff"), n.get("ref", "no ref"), reason))
    return lines


def pending(notices, as_of_day):
    """Notices not yet effective."""
    return [n for n in sort_notices(notices) if n["effective"] > as_of_day]


def conflicting_codes(notices):
    """Staff with two different codes effective the same day: the clerk must choose."""
    seen = {}
    bad = []
    for n in notices:
        if n["kind"] not in ("P6", "P9"):
            continue
        key = (n["staff"], n["effective"])
        code = n.get("tax_code", "")
        if key in seen and seen[key] != code:
            bad.append(key)
        seen[key] = code
    return sorted(set(bad))


def emergency_if_missing(master):
    """Give anyone without a code the emergency code, week 1/month 1 as it is a guess."""
    fixed = []
    for staff, rec in sorted(master.items()):
        if not rec.tax_code:
            rec.tax_code = taxcodes.EMERGENCY_CODE + " W1"
            fixed.append(staff)
    return fixed
