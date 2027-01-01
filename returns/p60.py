"""P60 end of year certificate (text).

A P60 shows what an employee was paid and what was deducted in the tax year.  The layout is
driven by SECTIONS, a list of (heading, rows); each row is (label, key, kind) where ``kind`` is
how to print the value from the year record: 'money' (pence), 'text' or 'count'.  A row whose
value is zero is still printed except those marked in OPTIONAL_ROWS, which are dropped when
zero (student loan, pension).

The statement that goes at the foot changed in 2018 (the 'Important - keep this' line) and again
in 2021 (the paragraph about the employee's gross pay including the value of benefits); the
version used is chosen by tax year end in ``footer_for``.
"""

from paysuite.core.dates import day_text
from paysuite.returns.fields import normalise_nino, pence_text
from paysuite.returns import taxcodes
from paysuite.returns.fields import pence_text
from paysuite.returns.periods import fortnight_number


PAGE_WIDTH = 70

SECTIONS = [
    ("Pay and Income Tax details", [
        ("Pay for Tax purposes in this employment", "taxable", "money"),
        ("Total for year (including pay from previous employers)", "taxable_total", "money"),
        ("Income Tax deducted in this employment", "tax", "money"),
        ("Total Income Tax for year", "tax_total", "money"),
    ]),
    ("National Insurance contributions in this employment", [
        ("Earnings at or above the Earnings Threshold", "pay", "money"),
        ("Employee's contributions", "ni", "money"),
    ]),
    ("Other deductions", [
        ("Student loan deductions", "student_loan", "money"),
        ("Employee pension contributions", "pension", "money"),
    ]),
    ("Employment", [
        ("Pay periods in the year", "periods", "count"),
        ("First pay date", "first_text", "text"),
        ("Last pay date", "last_text", "text"),
    ]),
]

OPTIONAL_ROWS = ("student_loan", "pension")

FOOTERS = {
    "old": [
        "Important - this form is evidence of your pay and tax deducted.",
        "Please keep it in a safe place.",
    ],
    "2018": [
        "Important - keep this certificate safe.",
        "You will need it to claim back tax, apply for credit, or support a tax return.",
    ],
    "2021": [
        "Important - keep this certificate safe.",
        "You will need it to claim back tax, apply for credit, or support a tax return.",
        "Pay shown includes the taxable value of any benefits that were put through payroll.",
    ],
}


def footer_for(tax_year_end):
    if tax_year_end >= 2021:
        return FOOTERS["2021"]
    if tax_year_end >= 2018:
        return FOOTERS["2018"]
    return FOOTERS["old"]


def _value_text(kind, value):
    if kind == "money":
        return pence_text(value)
    if kind == "count":
        return str(value)
    return str(value)


def _enrich(rec, previous=None):
    """Add the derived keys the layout reads."""
    out = dict(rec)
    prev_pay = (previous or {}).get("pay", 0)
    prev_tax = (previous or {}).get("tax", 0)
    out["taxable_total"] = rec.get("taxable", 0) + prev_pay
    out["tax_total"] = rec.get("tax", 0) + prev_tax
    out["first_text"] = day_text(rec["first_day"]) if rec.get("first_day") else "-"
    out["last_text"] = day_text(rec["last_day"]) if rec.get("last_day") else "-"
    return out


def render_p60(employer, emp, rec, tax_year_end, previous=None, copy_number=1):
    """Text of one certificate.

    employer: dict with name, paye_ref, address (list)
    emp: dict with payroll_id, forename, surname, nino, tax_code
    rec: a year record (yearend.new_year_record shape)
    previous: pay and tax from earlier employment this year, {"pay": p, "tax": t}, optional
    """
    data = _enrich(rec, previous)
    lines = []
    bar = "=" * PAGE_WIDTH
    lines.append(bar)
    lines.append(("P60 End of Year Certificate %d-%02d" % (tax_year_end - 1, tax_year_end % 100)).center(PAGE_WIDTH))
    lines.append(bar)
    lines.append("%-22s %s" % ("Employer:", employer.get("name", "")))
    for a in employer.get("address", []):
        lines.append("%-22s %s" % ("", a))
    lines.append("%-22s %s" % ("PAYE reference:", employer.get("paye_ref", "")))
    lines.append("")
    name = ("%s %s" % (emp.get("forename", ""), emp.get("surname", ""))).strip()
    lines.append("%-22s %s" % ("Employee:", name))
    lines.append("%-22s %s" % ("Works number:", emp.get("payroll_id", "")))
    lines.append("%-22s %s" % ("NI number:", normalise_nino(emp.get("nino")) or "-"))
    lines.append("%-22s %s" % ("Tax code at 5 April:", emp.get("tax_code") or "-"))
    lines.append("")
    for heading, rows in SECTIONS:
        body = []
        for label, key, kind in rows:
            value = data.get(key)
            if value is None:
                continue
            if key in OPTIONAL_ROWS and not value:
                continue
            if key in ("taxable_total", "tax_total") and not previous:
                continue
            body.append("  %-48s %14s" % (label, _value_text(kind, value)))
        if body:
            lines.append(heading)
            lines.extend(body)
            lines.append("")
    lines.extend(footer_for(tax_year_end))
    if copy_number > 1:
        lines.append("DUPLICATE COPY %d" % copy_number)
    lines.append(bar)
    return "\n".join(lines) + "\n"


def check_record(rec):
    """Sanity checks on a year record before a certificate is printed."""
    problems = []
    if rec.get("periods", 0) <= 0:
        problems.append("no pay periods")
    if rec.get("tax", 0) < 0:
        problems.append("negative tax for year: refund certificate needed, see the clerk")
    if rec.get("taxable", 0) > rec.get("pay", 0):
        problems.append("taxable pay exceeds NI pay")
    if rec.get("ni", 0) > rec.get("pay", 0):
        problems.append("NI more than pay")
    return problems


def render_all(employer, employees, book, tax_year_end, ids=None):
    """Render certificates for each id in ``ids`` (default: everyone in the book).

    Returns (documents, skipped) where documents is {id: text} and skipped is {id: [problems]}.
    """
    docs, skipped = {}, {}
    for pid in ids if ids is not None else book.ids():
        rec = book.record_for(pid)
        emp = employees.get(pid)
        if emp is None:
            skipped[pid] = ["no employee master record"]
            continue
        probs = check_record(rec)
        if probs:
            skipped[pid] = probs
            continue
        docs[pid] = render_p60(employer, emp, rec, tax_year_end)
    return docs, skipped


def index_page(employer, docs, tax_year_end):
    """Cover list for the box of printed certificates."""
    lines = ["P60 run for tax year ending 5 April %d" % tax_year_end,
             "Employer %s  (%s)" % (employer.get("name", ""), employer.get("paye_ref", "")),
             "%d certificates" % len(docs), ""]
    for pid in sorted(docs):
        lines.append("  %s" % pid)
    return "\n".join(lines) + "\n"


def write_documents(docs, folder, tax_year_end):
    """Write one text file per employee into ``folder`` (which must exist)."""
    paths = []
    for pid, text in docs.items():
        path = "%s/P60_%d_%s.txt" % (folder, tax_year_end, pid)
        with open(path, "w") as fh:
            fh.write(text)
        paths.append(path)
    return sorted(paths)


def reissue_note(original_totals, new_totals):
    """A short text for the employee when a corrected certificate replaces an earlier one."""
    diffs = []
    for key in ("pay", "taxable", "tax", "ni"):
        a, b = original_totals.get(key, 0), new_totals.get(key, 0)
        if a != b:
            diffs.append("%s changed from %s to %s" % (key, pence_text(a), pence_text(b)))
    if not diffs:
        return "No figures changed."
    return "; ".join(diffs) + "."


# ======================================================================
# (formerly p11.py)
# Deductions working sheet (the P11, as a text page).
#
# One sheet per employee per tax year; one row per pay period (fortnight).  The columns are:
#
#     period  pay date   pay      pay to date   free pay   taxable to date   tax to date   tax due
#
# For a cumulative code the free pay column is the cumulative figure from taxcodes.free_pay_for_period
# and 'tax due' is tax to date less tax to date on the row above.  For a week1/month1 code each row
# stands alone and 'pay to date' is shown but not used.
#
# NOTE the suite itself taxes at 20% over 485.00 a fortnight (see taxcodes.suite_period_tax) so a
# sheet built from the pay register will not agree with a sheet built from the code here unless
# the code is 1257L-like and the pay is above the threshold.  The sheet shows both; the column
# headed 'suite' is the one the payslip used.
# ======================================================================

HEAD = ("Per", "Pay date", "Pay", "To date", "Free pay", "Taxable", "Tax to date", "Due", "Suite")
COLS = (4, 11, 11, 12, 10, 12, 12, 10, 10)


def _fmt_row(cells):
    return "".join(str(c).rjust(w) if i else str(c).ljust(w) for i, (c, w) in enumerate(zip(cells, COLS)))


class Sheet(object):
    def __init__(self, payroll_id, name, code_text, tax_year_end):
        self.payroll_id = payroll_id
        self.name = name
        self.code = taxcodes.parse_code(code_text)
        self.tax_year_end = tax_year_end
        self.rows = []

    def add(self, pay_day, pay, suite_tax=None, pension=0):
        """Add a period.  ``pay`` is gross; taxable is pay less pension."""
        period = fortnight_number(pay_day)
        if self.rows and period <= self.rows[-1]["period"]:
            raise ValueError("periods must go up: %d after %d" % (period, self.rows[-1]["period"]))
        taxable_period = pay - pension
        prev = self.rows[-1] if self.rows else None
        to_date = (prev["to_date"] if prev else 0) + taxable_period
        free = taxcodes.free_pay_for_period(self.code, "F", period)
        if self.code.cumulative:
            tax_to_date = taxcodes.coded_cumulative_tax(self.code, "F", period, to_date)
            due = tax_to_date - (prev["tax_to_date"] if prev else 0)
            taxable = max(to_date - free, 0)
        else:
            taxable = max(taxable_period - taxcodes.free_pay_for_period(self.code, "F", 1), 0)
            due = taxable // 100 * 20
            tax_to_date = (prev["tax_to_date"] if prev else 0) + due
        self.rows.append({
            "period": period, "pay_day": pay_day, "pay": pay, "to_date": to_date, "free": free,
            "taxable": taxable, "tax_to_date": tax_to_date, "due": due,
            "suite": suite_tax if suite_tax is not None else
            taxcodes.suite_period_tax(taxable_period),
        })
        return self.rows[-1]

    def totals(self):
        return {
            "pay": sum(r["pay"] for r in self.rows),
            "due": sum(r["due"] for r in self.rows),
            "suite": sum(r["suite"] for r in self.rows),
        }

    def text(self):
        out = []
        out.append("Deductions working sheet %d-%02d" % (self.tax_year_end - 1, self.tax_year_end % 100))
        out.append("Employee %s  %s    Code %s" % (self.payroll_id, self.name, taxcodes.describe(self.code)))
        out.append(_fmt_row(HEAD))
        out.append("-" * sum(COLS))
        for r in self.rows:
            out.append(_fmt_row((
                r["period"], day_text(r["pay_day"]), pence_text(r["pay"]), pence_text(r["to_date"]),
                pence_text(r["free"]), pence_text(r["taxable"]), pence_text(r["tax_to_date"]),
                pence_text(r["due"]), pence_text(r["suite"]))))
        t = self.totals()
        out.append("-" * sum(COLS))
        out.append(_fmt_row(("", "Totals", pence_text(t["pay"]), "", "", "", "", pence_text(t["due"]),
                             pence_text(t["suite"]))))
        return "\n".join(out) + "\n"

    def disagreements(self):
        """Rows where the coded tax and the payslip tax differ, as (period, coded, suite)."""
        return [(r["period"], r["due"], r["suite"]) for r in self.rows if r["due"] != r["suite"]]


def sheet_from_history(payroll_id, name, code_text, tax_year_end, history):
    """history: list of (pay_day, gross, pension) tuples, any order."""
    sh = Sheet(payroll_id, name, code_text, tax_year_end)
    for pay_day, gross, pension in sorted(history):
        sh.add(pay_day, gross, pension=pension)
    return sh


def code_change_effect(sheet, new_code_text, from_period):
    """What the tax to date would have been had the new code applied from ``from_period``.

    Cumulative catch-up is the point of a cumulative code; this shows the clerk the size of the
    catch-up before a P9 notice is entered.
    """
    new = taxcodes.parse_code(new_code_text)
    last = sheet.rows[-1]
    old_due = last["tax_to_date"]
    ytd = last["to_date"]
    new_due = taxcodes.coded_cumulative_tax(new, "F", last["period"], ytd)
    return {"period": last["period"], "old": old_due, "new": new_due, "catch_up": new_due - old_due,
            "from_period": from_period}


def whole_year_check(sheet):
    """True when the periods on the sheet are consecutive from period 1 (nothing skipped)."""
    want = 1
    for r in sheet.rows:
        if r["period"] != want:
            return False
        want += 1
    return True
