"""Full Payment Submission builder.

One FullPaymentSubmission per pay date, one Employee block per person paid (or still on the
books with a nil payment: HMRC want those too, see ``NilPayment``).  The builders are thin
classes around xml.etree elements; each knows how to emit its own piece and nothing else, so
the leaver and starter variants are just flags on EmployeeBuilder.

Money goes in as integer pence and comes out as pounds text via ``fields.pence_text``.

2015  first version replaced the 2013 writer in legacy_rti (that is still there, do not delete)
2017  NIlettersAndValues block split out
2018  student loan element; postgraduate marker
2020  'OffPayrollWorker' and 'IrrEmp' dropped -- we never used them
2022  PayId changes: 'PayIdChgd'
"""

import xml.etree.ElementTree as ET
from paysuite.core.dates import day_text
from paysuite.returns import fields
from paysuite.returns.periods import period_number, tax_year_end_year
from paysuite.returns.studentloan import submission_plan_element
from paysuite.returns.taxcodes import parse_code, week1_basis_flag


NAMESPACE = "http://www.govtalk.gov.uk/taxation/PAYE/RTI/FullPaymentSubmission/%d-%d/1"
IR_ENV_NS = "http://www.govtalk.gov.uk/taxation/InternationalRTI/Envelope"
GOVTALK_NS = "http://www.govtalk.gov.uk/CM/envelope"


def _sub(parent, tag, text=None, **attrs):
    el = ET.SubElement(parent, tag, attrs)
    if text is not None:
        el.text = text
    return el


class SubmissionContext(object):
    """The things that are the same for every employee in one submission."""

    def __init__(self, employer_ref, accounts_office_ref, tax_year_end, frequency, payment_day,
                 period_end_day=None, sender="paysuite", software_version="4.3"):
        self.employer_ref = employer_ref
        self.accounts_office_ref = accounts_office_ref
        self.tax_year_end = tax_year_end
        self.frequency = frequency
        self.payment_day = payment_day
        self.period_end_day = period_end_day if period_end_day is not None else payment_day
        self.sender = sender
        self.software_version = software_version
        self.late_reason = None
        self.employment_allowance = False

    def office_and_ref(self):
        office, _, ref = self.employer_ref.partition("/")
        return office, ref

    def related_tax_year(self):
        # the tax year the payment belongs to, 'YY-YY'
        return "%02d-%02d" % ((self.tax_year_end - 1) % 100, self.tax_year_end % 100)

    def rti_frequency(self):
        return fields.FREQUENCY_FROM_LOCAL.get(self.frequency, self.frequency)


class EmployeeRecord(object):
    """What the submission needs to know about a person.  Plain attributes, set by keyword."""

    DEFAULTS = {
        "payroll_id": None,
        "nino": None,
        "forename": "",
        "initials": "",
        "surname": "",
        "title": None,
        "address": [],
        "postcode": None,
        "birth_date": None,
        "gender": None,
        "tax_code": "1257L",
        "student_plans": [],
        "starter_date": None,
        "starter_statement": None,
        "leave_date": None,
        "pay_after_leaving": False,
        "pension_ind": False,
        "hours_normally_worked": None,
        "payroll_id_changed_from": None,
        "ni_letter": "A",
        "irregular": False,
    }

    def __init__(self, **kw):
        for name, value in self.DEFAULTS.items():
            setattr(self, name, value if not isinstance(value, list) else list(value))
        for name, value in kw.items():
            if name not in self.DEFAULTS:
                raise TypeError("unknown employee field %r" % name)
            setattr(self, name, value)

    def full_name(self):
        parts = [self.forename, self.initials, self.surname]
        return " ".join(p for p in parts if p)


class PaymentFigures(object):
    """Pence amounts for one employee in one period, with year to date alongside."""

    def __init__(self, gross, taxable, tax, employee_ni, employer_ni=0, student_loan=0,
                 postgrad_loan=0, pension_employee=0, net=None, ytd_gross=None, ytd_tax=None,
                 ytd_taxable=None, ytd_ni=None, ytd_student_loan=0):
        self.gross = gross
        self.taxable = taxable
        self.tax = tax
        self.employee_ni = employee_ni
        self.employer_ni = employer_ni
        self.student_loan = student_loan
        self.postgrad_loan = postgrad_loan
        self.pension_employee = pension_employee
        self.net = net if net is not None else gross - tax - employee_ni - student_loan - pension_employee
        self.ytd_gross = ytd_gross if ytd_gross is not None else gross
        self.ytd_taxable = ytd_taxable if ytd_taxable is not None else taxable
        self.ytd_tax = ytd_tax if ytd_tax is not None else tax
        self.ytd_ni = ytd_ni if ytd_ni is not None else employee_ni
        self.ytd_student_loan = ytd_student_loan


class PaymentBuilder(object):
    """The <Payment> element for one employee."""

    def __init__(self, context, figures, record):
        self.context = context
        self.figures = figures
        self.record = record

    def build(self, parent):
        ctx, fig, rec = self.context, self.figures, self.record
        pay = _sub(parent, "Payment")
        _sub(pay, "PayFreq", ctx.rti_frequency())
        _sub(pay, "PmtDate", day_text(ctx.payment_day))
        if rec.irregular:
            _sub(pay, "IrrEmp", "yes")
        if ctx.rti_frequency().startswith("M"):
            _sub(pay, "MonthNo", str(period_number(ctx.payment_day, "M")))
        else:
            _sub(pay, "WeekNo", str(period_number(ctx.payment_day, "W")))
        if rec.leave_date is not None and ctx.payment_day > rec.leave_date and rec.pay_after_leaving:
            _sub(pay, "PayAfterLeaving", "yes")
        if rec.hours_normally_worked:
            _sub(pay, "HoursWorked", rec.hours_normally_worked)
        code = parse_code(rec.tax_code)
        tax = _sub(pay, "TaxCode", code.code_text())
        if week1_basis_flag(code):
            tax.set("BasisNonCumulative", "yes")
        _sub(pay, "TaxablePay", fields.pence_text(fig.taxable))
        _sub(pay, "TaxDeductedOrRefunded", fields.pence_text(fig.tax))
        _sub(pay, "NonTaxOrNICPmt", "0.00")
        if fig.pension_employee:
            _sub(pay, "EmpeePenContribnsPaid", fields.pence_text(fig.pension_employee))
        _sub(pay, "ItemsSubjectToClass1NIC", "0.00")
        _sub(pay, "PayAfterStatDeductions", fields.pence_text(fig.net))
        return pay

    def figures_to_date(self, parent):
        fig = self.figures
        ytd = _sub(parent, "FiguresToDate")
        _sub(ytd, "TaxablePay", fields.pence_text(fig.ytd_taxable))
        _sub(ytd, "TotalTax", fields.pence_text(fig.ytd_tax))
        if fig.ytd_student_loan:
            _sub(ytd, "StudentLoansTD", fields.pence_text(fig.ytd_student_loan))
        return ytd


class NIBlock(object):
    """The NIlettersAndValues element; one per employee, one letter."""

    def __init__(self, letter, gross_for_nic, employee_nic, employer_nic=0):
        self.letter = letter
        self.gross = gross_for_nic
        self.employee = employee_nic
        self.employer = employer_nic

    def build(self, parent):
        ni = _sub(parent, "NIlettersAndValues")
        _sub(ni, "NIletter", self.letter)
        _sub(ni, "GrossEarningsForNICsInPd", fields.pence_text(self.gross))
        _sub(ni, "GrossEarningsForNICsYTD", fields.pence_text(self.gross))
        _sub(ni, "EmpeeContribnsInPd", fields.pence_text(self.employee))
        _sub(ni, "EmpeeContribnsYTD", fields.pence_text(self.employee))
        return ni


class EmployeeBuilder(object):
    """One <Employee> block: details, employment, figures."""

    def __init__(self, context, record, figures):
        self.context = context
        self.record = record
        self.figures = figures
        self.is_starter = record.starter_date is not None and \
            record.starter_date > context.payment_day - 14
        self.is_leaver = record.leave_date is not None

    def _details(self, emp):
        rec = self.record
        det = _sub(emp, "EmployeeDetails")
        if rec.nino:
            _sub(det, "NINO", rec.nino)
        name = _sub(det, "Name")
        if rec.title:
            _sub(name, "Ttl", rec.title)
        if rec.forename:
            _sub(name, "Fore", rec.forename)
        if rec.initials:
            _sub(name, "Initials", rec.initials.replace(" ", ""))
        _sub(name, "Sur", rec.surname)
        if rec.address:
            addr = _sub(det, "Address")
            for line in rec.address[:4]:
                _sub(addr, "Line", line)
            if rec.postcode:
                _sub(addr, "UKPostcode", rec.postcode)
        if rec.birth_date:
            _sub(det, "BirthDate", rec.birth_date)
        if rec.gender:
            _sub(det, "Gender", rec.gender)
        return det

    def _starter(self, employment):
        rec = self.record
        st = _sub(employment, "Starter")
        _sub(st, "StartDate", day_text(rec.starter_date))
        _sub(st, "StartDec", rec.starter_statement or "A")
        return st

    def _leaver(self, employment):
        _sub(employment, "LeavingDate", day_text(self.record.leave_date))

    def _employment(self, emp):
        rec = self.record
        employment = _sub(emp, "Employment")
        if self.is_starter:
            self._starter(employment)
        if self.is_leaver:
            self._leaver(employment)
        _sub(employment, "PayId", rec.payroll_id)
        if rec.payroll_id_changed_from:
            _sub(employment, "PayIdChgd", "yes")
            _sub(employment, "PrevPayId", rec.payroll_id_changed_from)
        if rec.pension_ind:
            _sub(employment, "OccPenInd", "yes")
        return employment

    def build(self, parent):
        emp = _sub(parent, "Employee")
        self._details(emp)
        employment = self._employment(emp)
        pb = PaymentBuilder(self.context, self.figures, self.record)
        pb.build(employment)
        NIBlock(self.record.ni_letter, self.figures.gross, self.figures.employee_ni,
                self.figures.employer_ni).build(employment)
        plan, postgrad = submission_plan_element(self.record.student_plans)
        if plan or postgrad:
            sl = _sub(employment, "StudentLoan")
            if plan:
                _sub(sl, "PlanType", plan)
            if postgrad:
                _sub(sl, "PostgradLoan", "yes")
            _sub(sl, "StudentLoanRecovered", fields.pence_text(self.figures.student_loan
                                                                + self.figures.postgrad_loan))
        pb.figures_to_date(employment)
        return emp


class NilPayment(object):
    """Figures for somebody on the books who was not paid this period."""

    @staticmethod
    def figures():
        return PaymentFigures(0, 0, 0, 0)


class FullPaymentSubmission(object):
    """Collects employees and renders the document."""

    def __init__(self, context):
        self.context = context
        self._employees = []

    def add(self, record, figures):
        self._employees.append((record, figures))
        return self

    def add_nil(self, record):
        return self.add(record, NilPayment.figures())

    def __len__(self):
        return len(self._employees)

    def employees(self):
        return list(self._employees)

    def _header(self, root):
        ctx = self.context
        header = _sub(root, "IRheader")
        office, ref = ctx.office_and_ref()
        key = _sub(header, "Keys")
        _sub(key, "Key", "%s/%s" % (office, ref), Type="TaxOfficeNumber")
        _sub(header, "PeriodEnd", day_text(ctx.period_end_day))
        _sub(header, "DefaultCurrency", "GBP")
        _sub(header, "Sender", "Employer")
        return header

    def build(self):
        ctx = self.context
        root = ET.Element("IRenvelope")
        root.set("xmlns", NAMESPACE % ((ctx.tax_year_end - 1) % 100, ctx.tax_year_end % 100))
        self._header(root)
        fps = _sub(root, "FullPaymentSubmission")
        office, ref = ctx.office_and_ref()
        refs = _sub(fps, "EmpRefs")
        _sub(refs, "OfficeNo", office)
        _sub(refs, "PayeRef", ref)
        _sub(refs, "AORef", ctx.accounts_office_ref)
        _sub(fps, "RelatedTaxYear", ctx.related_tax_year())
        if ctx.late_reason:
            _sub(fps, "LateReason", ctx.late_reason)
        for record, figures in self._employees:
            EmployeeBuilder(ctx, record, figures).build(fps)
        return root

    def to_text(self):
        root = self.build()
        ET.indent(root, space="  ")
        return ET.tostring(root, encoding="unicode")

    def totals(self):
        """Pence totals over the whole submission, for the reconciliation."""
        t = {"gross": 0, "taxable": 0, "tax": 0, "ni": 0, "student_loan": 0, "net": 0, "employees": 0}
        for _, f in self._employees:
            t["gross"] += f.gross
            t["taxable"] += f.taxable
            t["tax"] += f.tax
            t["ni"] += f.employee_ni
            t["student_loan"] += f.student_loan + f.postgrad_loan
            t["net"] += f.net
            t["employees"] += 1
        return t


def wrap_govtalk(body_text, correlation_id, class_name="IR-PAYE-RTI-FPS", function="submit",
                 qualifier="request"):
    """Wrap a rendered IRenvelope in the message envelope.

    The envelope is built as text round the body, not re-parsed, so the body is byte for byte
    what was validated.  ``correlation_id`` is empty on a first send (the gateway sets it) and
    carries the earlier id on a resend of the same message.
    """
    lines = [
        '<GovTalkMessage xmlns="%s">' % GOVTALK_NS,
        "  <EnvelopeVersion>2.0</EnvelopeVersion>",
        "  <Header>",
        "    <MessageDetails>",
        "      <Class>%s</Class>" % class_name,
        "      <Qualifier>%s</Qualifier>" % qualifier,
        "      <Function>%s</Function>" % function,
        "      <CorrelationID>%s</CorrelationID>" % (correlation_id or ""),
        "    </MessageDetails>",
        "  </Header>",
        "  <Body>",
    ]
    for line in body_text.splitlines():
        lines.append("    " + line)
    lines.append("  </Body>")
    lines.append("</GovTalkMessage>")
    return "\n".join(lines) + "\n"


def parse_submission(text):
    """Read back a rendered FPS into a list of dicts (used by the reconciliation and the ledger)."""
    root = ET.fromstring(text)
    out = []
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag[: root.tag.index("}") + 1]
    fps = root.find(ns + "FullPaymentSubmission")
    if fps is None:
        return out
    for emp in fps.findall(ns + "Employee"):
        row = {}
        nino = emp.findtext(ns + "EmployeeDetails/" + ns + "NINO")
        row["nino"] = nino
        row["surname"] = emp.findtext(ns + "EmployeeDetails/" + ns + "Name/" + ns + "Sur")
        row["pay_id"] = emp.findtext(ns + "Employment/" + ns + "PayId")
        pay = emp.find(ns + "Employment/" + ns + "Payment")
        row["taxable"] = fields.pence_from_text(pay.findtext(ns + "TaxablePay", "0")) if pay is not None else 0
        row["net"] = fields.pence_from_text(pay.findtext(ns + "PayAfterStatDeductions", "0")) \
            if pay is not None else 0
        row["tax"] = fields.pence_from_text(pay.findtext(ns + "TaxDeductedOrRefunded", "0")) \
            if pay is not None else 0
        ni = emp.find(ns + "Employment/" + ns + "NIlettersAndValues")
        row["gross"] = fields.pence_from_text(ni.findtext(ns + "GrossEarningsForNICsInPd", "0")) \
            if ni is not None else 0
        row["ni"] = fields.pence_from_text(ni.findtext(ns + "EmpeeContribnsInPd", "0")) if ni is not None else 0
        ytd = emp.find(ns + "Employment/" + ns + "FiguresToDate")
        row["ytd_tax"] = fields.pence_from_text(ytd.findtext(ns + "TotalTax", "0")) if ytd is not None else 0
        sl = emp.find(ns + "Employment/" + ns + "StudentLoan")
        row["student_loan"] = fields.pence_from_text(sl.findtext(ns + "StudentLoanRecovered", "0")) \
            if sl is not None else 0
        row["leaver"] = emp.find(ns + "Employment/" + ns + "LeavingDate") is not None
        row["starter"] = emp.find(ns + "Employment/" + ns + "Starter") is not None
        out.append(row)
    return out


# ======================================================================
# (formerly batching.py)
# Splitting a large submission into several messages.
#
# The gateway took at most 5,000 employees per message in 2015 and 3,000 from 2019 (they changed
# their minds; nobody told us why).  With our payroll size this has never been needed, but the
# year-end reconstruction of a very old scheme once hit it, so the code is kept and is exercised
# by the volume test.  ``chunks`` is a generator; ``split_submission`` builds the full objects.
# ======================================================================

LIMITS = [(2015, 5000), (2019, 3000)]


def limit_for(tax_year_end):
    lim = LIMITS[0][1]
    for from_year, n in LIMITS:
        if tax_year_end >= from_year:
            lim = n
    return lim


def chunks(items, size):
    if size <= 0:
        raise ValueError("size must be positive")
    for i in range(0, len(items), size):
        yield items[i:i + size]


def split_submission(sub, size=None):
    """Return a list of FullPaymentSubmission, each holding at most ``size`` employees.

    The context object is shared, so a late reason set on it applies to every part.  Totals over
    the parts add up to the totals of the whole; ``check_split`` verifies that.
    """
    size = size or limit_for(sub.context.tax_year_end)
    parts = []
    for group in chunks(sub.employees(), size):
        part = FullPaymentSubmission(sub.context)
        for rec, fig in group:
            part.add(rec, fig)
        parts.append(part)
    return parts


def check_split(whole, parts):
    w = whole.totals()
    summed = {k: 0 for k in w}
    for p in parts:
        for k, v in p.totals().items():
            summed[k] += v
    return summed == w


def part_labels(n):
    """'1 of 3' style labels for the notes in the ledger."""
    return ["%d of %d" % (i + 1, n) for i in range(n)]
