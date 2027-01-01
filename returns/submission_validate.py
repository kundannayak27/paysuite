"""Pre-send validation of a rendered FPS.

Two layers.  RULES is the table of single-field checks, keyed by a path relative to the
<Employee> element (or to the submission for the header rules); each row names the format in
``fields``.  After that come the cross checks, ordinary functions, that look at the figures
together.  Every finding is a Finding(code, severity, path, message).  An error stops the
submission going into the ledger as ready; a warning is printed and does not.

The codes are our own -- the gateway returns its own numbers, which the clerk copies into the
ledger by hand (see ``ledger.record_response``).  Keep these stable: the exception reports
group on them.
"""

import xml.etree.ElementTree as ET

from paysuite.returns import fields
from paysuite.returns.fields import pence_from_text

ERROR = "E"
WARNING = "W"

# (code, path under Employee, format, severity, required)
RULES = [
    ("V101", "EmployeeDetails/NINO", "nino", ERROR, False),
    ("V102", "EmployeeDetails/Name/Fore", "forename", WARNING, False),
    ("V103", "EmployeeDetails/Name/Sur", "surname", ERROR, True),
    ("V104", "EmployeeDetails/Address/UKPostcode", "postcode", WARNING, False),
    ("V105", "EmployeeDetails/BirthDate", "date", ERROR, False),
    ("V106", "EmployeeDetails/Gender", "gender", ERROR, False),
    ("V107", "Employment/PayId", "payroll_id", ERROR, True),
    ("V108", "Employment/Payment/PayFreq", "frequency", ERROR, True),
    ("V109", "Employment/Payment/PmtDate", "date", ERROR, True),
    ("V110", "Employment/Payment/TaxCode", "tax_code", ERROR, True),
    ("V111", "Employment/Payment/TaxablePay", "pay", ERROR, True),
    ("V112", "Employment/Payment/TaxDeductedOrRefunded", "pay_signed", ERROR, True),
    ("V113", "Employment/Payment/PayAfterStatDeductions", "pay_signed", ERROR, True),
    ("V114", "Employment/Starter/StartDate", "date", ERROR, False),
    ("V115", "Employment/LeavingDate", "date", ERROR, False),
    ("V116", "Employment/NIlettersAndValues/GrossEarningsForNICsInPd", "pay_signed", ERROR, False),
    ("V117", "Employment/NIlettersAndValues/EmpeeContribnsInPd", "pay_signed", ERROR, False),
]

HEADER_RULES = [
    ("H201", "EmpRefs/OfficeNo", "length", (3, 3), "office number must be three digits"),
    ("H202", "EmpRefs/PayeRef", "length", (1, 10), "PAYE reference is 1 to 10 characters"),
    ("H203", "EmpRefs/AORef", "accounts_office_ref", None, None),
]

NI_LETTERS = "ABCFHIJLMSVXZ"


class Finding(object):
    def __init__(self, code, severity, path, message, who=None):
        self.code = code
        self.severity = severity
        self.path = path
        self.message = message
        self.who = who

    def is_error(self):
        return self.severity == ERROR

    def line(self):
        who = " [%s]" % self.who if self.who else ""
        return "%s %s %s%s: %s" % (self.code, self.severity, self.path, who, self.message)

    def __repr__(self):
        return "Finding(%s)" % self.line()


def _strip_ns(root):
    # the submission carries a default namespace; the rules are written without it
    for el in root.iter():
        if "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def _who(emp):
    pid = emp.findtext("Employment/PayId")
    nino = emp.findtext("EmployeeDetails/NINO")
    return pid or nino or "?"


def _field_findings(emp):
    out = []
    who = _who(emp)
    for code, path, fmt, severity, required in RULES:
        node = emp.find(path)
        if node is None:
            if required:
                out.append(Finding(code, ERROR, path, "required element missing", who))
            continue
        text = (node.text or "").strip()
        if text == "" and not required:
            out.append(Finding(code, WARNING, path, "empty element", who))
            continue
        msg = fields.check(fmt, text)
        if msg is not None:
            out.append(Finding(code, severity, path, msg, who))
    return out


def _header_findings(fps):
    out = []
    for code, path, fmt, arg, message in HEADER_RULES:
        node = fps.find(path)
        if node is None:
            out.append(Finding(code, ERROR, path, "required element missing"))
            continue
        text = (node.text or "").strip()
        if fmt == "length":
            low, high = arg
            ok = low <= len(text) <= high
            if code == "H201":
                ok = ok and text.isdigit()
            if not ok:
                out.append(Finding(code, ERROR, path, message))
        else:
            msg = fields.check(fmt, text)
            if msg:
                out.append(Finding(code, ERROR, path, msg))
    return out


def _money(emp, path):
    node = emp.find(path)
    if node is None or node.text is None:
        return None
    try:
        return pence_from_text(node.text)
    except ValueError:
        return None


def _cross_checks(emp):
    out = []
    who = _who(emp)
    taxable = _money(emp, "Employment/Payment/TaxablePay")
    tax = _money(emp, "Employment/Payment/TaxDeductedOrRefunded")
    net = _money(emp, "Employment/Payment/PayAfterStatDeductions")
    gross = _money(emp, "Employment/NIlettersAndValues/GrossEarningsForNICsInPd")
    ni = _money(emp, "Employment/NIlettersAndValues/EmpeeContribnsInPd")
    if None not in (taxable, gross) and taxable > gross:
        out.append(Finding("X301", ERROR, "Payment/TaxablePay", "taxable pay is more than NIC pay", who))
    if None not in (tax, taxable) and tax > taxable and taxable > 0:
        out.append(Finding("X302", ERROR, "Payment/TaxDeductedOrRefunded", "tax is more than taxable pay", who))
    if None not in (net, gross, tax, ni):
        sl = _money(emp, "Employment/StudentLoan/StudentLoanRecovered") or 0
        pen = _money(emp, "Employment/Payment/EmpeePenContribnsPaid") or 0
        expect = gross - tax - ni - sl - pen
        if expect != net:
            out.append(Finding("X303", ERROR, "Payment/PayAfterStatDeductions",
                               "net %s does not equal gross less deductions (%s)" % (
                                   fields.pence_text(net), fields.pence_text(expect)), who))
    letter = emp.findtext("Employment/NIlettersAndValues/NIletter")
    if letter is not None and (len(letter) != 1 or letter not in NI_LETTERS):
        out.append(Finding("X304", ERROR, "NIlettersAndValues/NIletter", "NI letter %r is not in use" % letter, who))
    if emp.find("Employment/LeavingDate") is not None and emp.find("Employment/Starter") is not None:
        s = emp.findtext("Employment/Starter/StartDate")
        l = emp.findtext("Employment/LeavingDate")
        if s and l and l < s:
            out.append(Finding("X305", ERROR, "Employment/LeavingDate", "leaving date before start date", who))
    nino = emp.findtext("EmployeeDetails/NINO")
    if nino is None:
        has_addr = emp.find("EmployeeDetails/Address") is not None
        has_dob = emp.find("EmployeeDetails/BirthDate") is not None
        has_gender = emp.find("EmployeeDetails/Gender") is not None
        if not (has_addr and has_dob and has_gender):
            out.append(Finding("X306", ERROR, "EmployeeDetails",
                               "no NINO: address, birth date and gender are all needed", who))
    return out


def _duplicates(fps):
    out = []
    seen_ids = {}
    seen_ninos = {}
    for emp in fps.findall("Employee"):
        pid = emp.findtext("Employment/PayId")
        nino = emp.findtext("EmployeeDetails/NINO")
        if pid:
            if pid in seen_ids:
                out.append(Finding("X310", ERROR, "Employment/PayId", "payroll id used twice", pid))
            seen_ids[pid] = True
        if nino:
            if nino in seen_ninos and seen_ninos[nino] != pid:
                out.append(Finding("X311", WARNING, "EmployeeDetails/NINO",
                                   "same NINO under payroll ids %s and %s" % (seen_ninos[nino], pid), pid))
            seen_ninos[nino] = pid
    return out


def _date_range_findings(fps, expect_year_end):
    out = []
    lo = "%04d-04-06" % (expect_year_end - 1)
    hi = "%04d-04-05" % expect_year_end
    for emp in fps.findall("Employee"):
        d = emp.findtext("Employment/Payment/PmtDate")
        if d and not (lo <= d <= hi):
            out.append(Finding("X320", ERROR, "Payment/PmtDate",
                               "payment date %s outside tax year %s to %s" % (d, lo, hi), _who(emp)))
    return out


def validate_text(text, expect_year_end=None):
    """Validate a rendered IRenvelope.  Returns a list of Finding."""
    try:
        root = _strip_ns(ET.fromstring(text))
    except ET.ParseError as exc:
        return [Finding("P001", ERROR, "/", "not well formed: %s" % exc)]
    fps = root.find("FullPaymentSubmission")
    if fps is None:
        return [Finding("P002", ERROR, "/", "no FullPaymentSubmission element")]
    findings = []
    findings.extend(_header_findings(fps))
    related = fps.findtext("RelatedTaxYear")
    if related is None or len(related) != 5 or related[2] != "-":
        findings.append(Finding("H210", ERROR, "RelatedTaxYear", "related tax year must look like 23-24"))
    elif expect_year_end is None:
        expect_year_end = 2000 + int(related[3:])
    employees = fps.findall("Employee")
    if not employees:
        findings.append(Finding("P003", ERROR, "FullPaymentSubmission", "no employees in submission"))
    for emp in employees:
        findings.extend(_field_findings(emp))
        findings.extend(_cross_checks(emp))
    findings.extend(_duplicates(fps))
    if expect_year_end:
        findings.extend(_date_range_findings(fps, expect_year_end))
    return findings


def errors_only(findings):
    return [f for f in findings if f.is_error()]


def summarise(findings):
    """One line per code with a count, for the period close page."""
    counts = {}
    for f in findings:
        counts.setdefault((f.code, f.severity), 0)
        counts[(f.code, f.severity)] += 1
    lines = []
    for (code, sev), n in sorted(counts.items()):
        lines.append("%s %s x%d" % (code, sev, n))
    return lines


def ready_to_send(findings):
    return not errors_only(findings)


# kept for the 2016 caller in legacy_rti which expects (ok, [strings])
def validate_for_old_caller(text):
    fs = validate_text(text)
    return (ready_to_send(fs), [f.line() for f in fs])
