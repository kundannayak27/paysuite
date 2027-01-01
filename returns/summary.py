"""Glue between the pay period close and the returns package.

``prepare_period`` takes the EmployeePay list for a closed period and the employee master and
returns everything the clerk needs: the FPS text, the validation findings, the reconciliation
and, if the findings allow, a draft ledger entry.  Nothing is sent.  Nothing is written
unless ``save_bundle`` is called.

The employee master is a CSV the clerk keeps (the HR export, cut down):

    staff,forename,surname,nino,birth,gender,taxcode,loans,start,leave,address,postcode

``loans`` is a '+'-joined list of plan codes or flags; ``start`` and ``leave`` are ISO dates;
``address`` is ';' separated lines.  Extra columns are ignored, missing ones are blank.
"""

import csv
import io
from paysuite.core.dates import day_text
from paysuite.returns import correlation, fields, reconcile, studentloan, submission_validate
from paysuite.returns.fps_builder import (
    EmployeeRecord,
    FullPaymentSubmission,
    PaymentFigures,
    SubmissionContext,
    parse_submission,
    wrap_govtalk,
)
from paysuite.returns.periods import period_number, tax_year_end_year
from paysuite.returns.taxcodes import EMERGENCY_CODE, parse_code
from paysuite.returns import fields


MASTER_COLUMNS = ["staff", "forename", "surname", "nino", "birth", "gender", "taxcode", "loans",
                  "start", "leave", "address", "postcode"]


def _iso_to_day(text):
    text = (text or "").strip()
    if not text:
        return None
    from datetime import date

    y, m, d = text.split("-")
    return date(int(y), int(m), int(d)).toordinal()


def load_master(text):
    """Parse the master CSV text into {staff number: EmployeeRecord}."""
    out = {}
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        staff = (row.get("staff") or "").strip()
        if not staff:
            continue
        plans = []
        for flag in (row.get("loans") or "").split("+"):
            plan = studentloan.plan_from_flag(flag)
            if plan:
                plans.append(plan)
        rec = EmployeeRecord(
            payroll_id=staff,
            nino=fields.normalise_nino(row.get("nino")),
            forename=(row.get("forename") or "").strip(),
            surname=(row.get("surname") or "").strip(),
            birth_date=(row.get("birth") or "").strip() or None,
            gender=(row.get("gender") or "").strip().upper() or None,
            tax_code=(row.get("taxcode") or "").strip() or EMERGENCY_CODE,
            student_plans=plans,
            starter_date=_iso_to_day(row.get("start")),
            leave_date=_iso_to_day(row.get("leave")),
            address=[a.strip() for a in (row.get("address") or "").split(";") if a.strip()],
            postcode=(row.get("postcode") or "").strip().upper() or None,
        )
        out[staff] = rec
    return out


def master_to_text(master):
    """Inverse of load_master, for the clerk's own backups."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(MASTER_COLUMNS)
    for staff in sorted(master):
        r = master[staff]
        w.writerow([
            staff, r.forename, r.surname, r.nino or "", r.birth_date or "", r.gender or "", r.tax_code,
            "+".join(r.student_plans),
            day_text(r.starter_date) if r.starter_date else "",
            day_text(r.leave_date) if r.leave_date else "",
            ";".join(r.address), r.postcode or "",
        ])
    return buf.getvalue()


def default_record(pay):
    """Placeholder master for somebody paid who is not in the master file."""
    return EmployeeRecord(payroll_id=pay.name, surname=pay.name, tax_code=EMERGENCY_CODE)


def figures_from_pay(pay, record, ytd=None, tax_year_end=None, periods=26):
    """PaymentFigures for one EmployeePay.

    taxable pay is gross less pension (pension comes off before tax).  Student loan, where the
    master says the employee has a plan, is recovered from NI-able pay and reduces net; the
    payroll itself never computes it, so the number is worked here and a note goes on the bundle.
    """
    taxable = pay.gross - pay.pension
    sl = 0
    pg = 0
    if record.student_plans and tax_year_end:
        under = [p for p in record.student_plans if p != "PG"]
        if under:
            sl = studentloan.deduction(sorted(under)[0], tax_year_end, periods, pay.gross)
        if "PG" in record.student_plans:
            pg = studentloan.deduction("PG", tax_year_end, periods, pay.gross)
    y = ytd or {}
    return PaymentFigures(
        gross=pay.gross, taxable=taxable, tax=pay.tax, employee_ni=pay.ni, student_loan=sl,
        postgrad_loan=pg, pension_employee=pay.pension,
        net=pay.gross - pay.pension - pay.tax - pay.ni - sl - pg,
        ytd_gross=y.get("pay", 0) + pay.gross,
        ytd_taxable=y.get("taxable", 0) + taxable,
        ytd_tax=y.get("tax", 0) + pay.tax,
        ytd_ni=y.get("ni", 0) + pay.ni,
        ytd_student_loan=y.get("student_loan", 0) + sl + pg,
    )


def build_fps(pays, master, context, book=None):
    """Build a FullPaymentSubmission from EmployeePay objects.

    Staff paid no money this period but listed in the master as still employed get a nil
    payment line -- unless they have already left.
    """
    sub = FullPaymentSubmission(context)
    seen = set()
    for pay in sorted(pays, key=lambda p: p.name):
        rec = master.get(pay.name) or default_record(pay)
        ytd = None
        if book is not None and pay.name in book.ids():
            ytd = book.record_for(pay.name)
        fig = figures_from_pay(pay, rec, ytd, context.tax_year_end,
                               periods=26)
        sub.add(rec, fig)
        seen.add(pay.name)
    for staff in sorted(master):
        if staff in seen:
            continue
        rec = master[staff]
        if rec.leave_date is not None and rec.leave_date < context.payment_day - 14:
            continue
        if rec.starter_date is not None and rec.starter_date > context.payment_day:
            continue
        sub.add_nil(rec)
    return sub


class Bundle(object):
    """Result of prepare_period."""

    def __init__(self):
        self.submission = None
        self.xml = ""
        self.findings = []
        self.reconciliation = None
        self.entry = None
        self.notes = []

    @property
    def ready(self):
        return submission_validate.ready_to_send(self.findings) and \
            (self.reconciliation is None or self.reconciliation.clean())


def prepare_period(pays, master, context, ledger=None, book=None, correction=False, send_day=None):
    """Build, validate, reconcile and (if ready, and a ledger is given) record a draft."""
    b = Bundle()
    b.submission = build_fps(pays, master, context, book)
    b.xml = b.submission.to_text()
    b.findings = submission_validate.validate_text(b.xml, context.tax_year_end)
    rows = parse_submission(b.xml)
    b.reconciliation = reconcile.Reconciliation(list(pays), rows).run()
    reason = correlation.late_reason_needed(
        context.payment_day, send_day if send_day is not None else context.payment_day, correction)
    if reason:
        context.late_reason = reason
        b.notes.append("late reason %s: %s" % (reason, correlation.describe_reason(reason)))
    for p in pays:
        if p.name not in master:
            b.notes.append("%s paid but not in the master file" % p.name)
    sl_total = b.submission.totals()["student_loan"]
    if sl_total:
        b.notes.append("student loan recovered this period: %s (not in the payroll register)" %
                       fields.pence_text(sl_total))
    if ledger is not None and submission_validate.ready_to_send(b.findings):
        b.entry = ledger.add_draft(context.tax_year_end, "F", context.payment_day, b.xml)
    return b


def message_text(bundle, correlation_id=""):
    """The enveloped message for the clerk to upload."""
    return wrap_govtalk(bundle.xml, correlation_id)


def save_bundle(bundle, folder):
    """Write the XML and the report next to each other.  ``folder`` must exist."""
    from paysuite.returns.ledger import entry_filename

    name = entry_filename(bundle.entry) if bundle.entry else "unrecorded.xml"
    path = "%s/%s" % (folder, name)
    with open(path, "w") as fh:
        fh.write(message_text(bundle, ""))
    report = path[:-4] + ".txt"
    with open(report, "w") as fh:
        fh.write(bundle.reconciliation.report())
        for f in bundle.findings:
            fh.write(f.line() + "\n")
        for n in bundle.notes:
            fh.write("note: " + n + "\n")
    return path, report


def period_banner(context):
    return "FPS %s  pay date %s  period %d of tax year ending %d" % (
        context.rti_frequency(), day_text(context.payment_day),
        period_number(context.payment_day, context.frequency), tax_year_end_year(context.payment_day))


def parse_code_safe(raw):
    try:
        return parse_code(raw)
    except ValueError:
        return None


# ======================================================================
# (formerly employer.py)
# Employer and scheme registry for the returns.
#
# An employer here is one PAYE scheme: a three digit office number, a reference, and the
# Accounts Office reference the payments go under.  The suite runs one scheme for direct staff
# and one for the agency on-cost (the agency staff are paid by the agencies, but the on-cost
# gets reported under our second scheme), though in 2019 someone merged them in the config
# and un-merged them in 2020; ``SCHEMES`` is the un-merged version.
#
# Everything here is data plus small lookups.  No file is read: the clerk's local config is
# applied with ``apply_overrides`` from a dict.
# ======================================================================

SCHEMES = {
    "DIRECT": {
        "name": "Direct staff",
        "employer_ref": "120/PW40117",
        "accounts_office_ref": "120PA00411703",
        "frequency": "F",
        "contact": "payroll",
        "employment_allowance": True,
        "levy": False,
    },
    "AGENCY": {
        "name": "Agency on-cost",
        "employer_ref": "120/PW40118",
        "accounts_office_ref": "120PA00411805",
        "frequency": "F",
        "contact": "payroll",
        "employment_allowance": False,
        "levy": False,
    },
}

DEFAULT_SCHEME = "DIRECT"


class UnknownScheme(KeyError):
    pass


def scheme(key=None):
    key = key or DEFAULT_SCHEME
    try:
        return dict(SCHEMES[key])
    except KeyError:
        raise UnknownScheme(key)


def scheme_for_staff_number(staff):
    """Agency staff numbers start E9, except the E973 block which is direct staff."""
    if staff.startswith("E9") and not staff.startswith("E973"):
        return "AGENCY"
    return "DIRECT"


def split_by_scheme(pays):
    """Group EmployeePay objects by the scheme their staff number falls under."""
    groups = {}
    for p in pays:
        groups.setdefault(scheme_for_staff_number(p.name), []).append(p)
    return groups


def apply_overrides(overrides):
    """Return a copy of SCHEMES with overrides merged in: {key: {field: value}}.

    Unknown keys raise; the references are format checked.
    """
    merged = {k: dict(v) for k, v in SCHEMES.items()}
    for key, changes in overrides.items():
        if key not in merged:
            raise UnknownScheme(key)
        merged[key].update(changes)
    for key, s in merged.items():
        for name, fmt in (("employer_ref", "employer_ref"), ("accounts_office_ref", "accounts_office_ref")):
            msg = fields.check(fmt, s[name])
            if msg:
                raise ValueError("%s %s: %s" % (key, name, msg))
    return merged


def check_registry(registry=None):
    """Format check every scheme; returns list of problems."""
    registry = registry or SCHEMES
    problems = []
    for key, s in sorted(registry.items()):
        for name, fmt in (("employer_ref", "employer_ref"), ("accounts_office_ref", "accounts_office_ref")):
            msg = fields.check(fmt, s[name])
            if msg:
                problems.append("%s %s: %s" % (key, name, msg))
    refs = [s["employer_ref"] for s in registry.values()]
    if len(set(refs)) != len(refs):
        problems.append("two schemes share an employer reference")
    return problems


def make_context(key, tax_year_end, payment_day, period_end_day=None, registry=None):
    from paysuite.returns.fps_builder import SubmissionContext

    s = (registry or SCHEMES)[key]
    ctx = SubmissionContext(s["employer_ref"], s["accounts_office_ref"], tax_year_end, s["frequency"],
                            payment_day, period_end_day)
    ctx.employment_allowance = s["employment_allowance"]
    return ctx


def employer_block(key):
    """The dict the P60 and leaver forms want."""
    s = SCHEMES[key]
    return {"name": "Northern Distribution Ltd - " + s["name"], "paye_ref": s["employer_ref"],
            "address": ["Unit 4 Trafford Park", "Manchester", "M17 1AB"]}
