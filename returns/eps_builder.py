"""Employer Payment Summary.

Sent monthly (by the 19th) when there is something to say that the FPS does not carry: a
month with no payments, recoverable statutory pay, the apprenticeship levy position, employment
allowance, or the final submission of the tax year.  We pay fortnightly so most months need no
EPS at all; the old rule "no EPS means nothing to report" was withdrawn in 2020 but the code
that decides it is still here.

This module is table driven.  _ELEMENTS says which element comes from which key of the summary
dict and how it is formatted; build_eps walks it in order.  Adding an element means adding a
row, and a test in the clerk's checklist.
"""

import xml.etree.ElementTree as ET

from paysuite.core.dates import day_text
from paysuite.returns.fields import pence_text
from paysuite.returns.periods import tax_month, tax_month_start

# (element path, summary key, formatter, only when)
_ELEMENTS = [
    ("RecoverableAmounts/SMPRecovered", "smp_recovered", "money", None),
    ("RecoverableAmounts/SPPRecovered", "spp_recovered", "money", None),
    ("RecoverableAmounts/SAPRecovered", "sap_recovered", "money", None),
    ("RecoverableAmounts/ShPPRecovered", "shpp_recovered", "money", None),
    ("RecoverableAmounts/NICCompensationOnSMP", "smp_nic_comp", "money", None),
    ("RecoverableAmounts/CISDeductionsSuffered", "cis_suffered", "money", None),
    ("ApprenticeshipLevy/LevyDueYTD", "levy_due_ytd", "money", "levy"),
    ("ApprenticeshipLevy/TaxMonth", "tax_month", "int", "levy"),
    ("ApprenticeshipLevy/LevyAllowance", "levy_allowance", "money", "levy"),
    ("EmploymentAllowanceIndicator", "employment_allowance", "yes", None),
    ("FinalSubmission/BecauseSchemeCeased", "scheme_ceased", "yes", "final"),
    ("FinalSubmission/DateSchemeCeased", "ceased_date", "date", "final"),
    ("FinalSubmission/IfYouAreSubmittingFinalEPS", "final", "yes", "final"),
]

NO_PAYMENT_STYLES = ("single", "range")


class EpsError(ValueError):
    pass


def _fmt(kind, value):
    if kind == "money":
        return pence_text(value)
    if kind == "int":
        return str(int(value))
    if kind == "yes":
        return "yes"
    if kind == "date":
        return day_text(value)
    raise EpsError("formatter %s" % kind)


def _present(kind, value):
    if value is None:
        return False
    if kind == "money":
        return value != 0
    if kind == "yes":
        return bool(value)
    return True


def new_summary(**kw):
    """A summary dict with every key the table reads, all empty."""
    base = {}
    for _, key, _, _ in _ELEMENTS:
        base[key] = None
    base.update({
        "no_payment_from": None,
        "no_payment_to": None,
        "no_payment_style": "single",
        "period_of_inactivity_from": None,
        "period_of_inactivity_to": None,
        "late_reason": None,
        "levy": False,
        "final": False,
        "recover_months": [],
    })
    for k, v in kw.items():
        if k not in base:
            raise EpsError("unknown summary key %r" % k)
        base[k] = v
    if base["levy"] and base["tax_month"] is None:
        raise EpsError("levy figures need the tax month")
    if base["final"] is False:
        base["final"] = False
    return base


def needs_eps(summary):
    """True when this summary has anything in it worth sending."""
    if summary["no_payment_from"] is not None or summary["period_of_inactivity_from"] is not None:
        return True
    if summary["final"]:
        return True
    for path, key, kind, cond in _ELEMENTS:
        if cond is not None and not summary.get(cond):
            continue
        if _present(kind, summary[key]):
            return True
    return False


def _ensure(root, path):
    node = root
    for part in path.split("/"):
        nxt = node.find(part)
        if nxt is None:
            nxt = ET.SubElement(node, part)
        node = nxt
    return node


def build_eps(employer_ref, accounts_office_ref, tax_year_end, month_day, summary):
    """Return the EPS as an Element.

    ``month_day`` is any day in the tax month being reported; it fixes the tax month and the
    PeriodEnd of the header (the 5th of the following calendar month).
    """
    if not needs_eps(summary):
        raise EpsError("nothing to report")
    root = ET.Element("IRenvelope")
    header = ET.SubElement(root, "IRheader")
    office, _, ref = employer_ref.partition("/")
    keys = ET.SubElement(header, "Keys")
    ET.SubElement(keys, "Key", {"Type": "TaxOfficeNumber"}).text = "%s/%s" % (office, ref)
    month = tax_month(month_day)
    end_text = _month_end_text(tax_year_end, month)
    ET.SubElement(header, "PeriodEnd").text = end_text
    ET.SubElement(header, "DefaultCurrency").text = "GBP"
    eps = ET.SubElement(root, "EmployerPaymentSummary")
    refs = ET.SubElement(eps, "EmpRefs")
    ET.SubElement(refs, "OfficeNo").text = office
    ET.SubElement(refs, "PayeRef").text = ref
    ET.SubElement(refs, "AORef").text = accounts_office_ref
    _no_payment_block(eps, summary)
    _inactivity_block(eps, summary)
    for path, key, kind, cond in _ELEMENTS:
        if cond is not None and not summary.get(cond):
            continue
        value = summary[key]
        if not _present(kind, value):
            continue
        node = _ensure(eps, path.rsplit("/", 1)[0]) if "/" in path else eps
        ET.SubElement(node, path.rsplit("/", 1)[-1]).text = _fmt(kind, value)
    ET.SubElement(eps, "RelatedTaxYear").text = "%02d-%02d" % ((tax_year_end - 1) % 100, tax_year_end % 100)
    if summary["late_reason"]:
        ET.SubElement(eps, "LateReason").text = summary["late_reason"]
    return root


def _month_end_text(tax_year_end, month):
    # tax month n ends on the 5th of calendar month (4 + n), rolling into the next year after December
    cal = 4 + month
    year = tax_year_end - 1
    if cal > 12:
        cal -= 12
        year += 1
    return "%04d-%02d-05" % (year, cal)


def _no_payment_block(eps, summary):
    start = summary["no_payment_from"]
    if start is None:
        return
    if summary["no_payment_style"] not in NO_PAYMENT_STYLES:
        raise EpsError("no payment style")
    node = ET.SubElement(eps, "NoPaymentForPeriod")
    node.append(_pair("From", start))
    end = summary["no_payment_to"]
    if summary["no_payment_style"] == "range" and end is None:
        raise EpsError("range needs an end day")
    if end is not None:
        node.append(_pair("To", end))


def _inactivity_block(eps, summary):
    start = summary["period_of_inactivity_from"]
    if start is None:
        return
    node = ET.SubElement(eps, "PeriodOfInactivity")
    node.append(_pair("From", start))
    node.append(_pair("To", summary["period_of_inactivity_to"] or start))


def _pair(tag, day):
    el = ET.Element(tag)
    el.text = day_text(day)
    return el


def eps_text(root):
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode")


def months_without_payment(paid_days, tax_year_end):
    """Tax months (1-12) of the year with no payment date in them.

    ``paid_days`` is a list of day ordinals.  A month with no payment needs an EPS saying so,
    sent by the 19th of the next month.
    """
    seen = set()
    for d in paid_days:
        seen.add(tax_month(d))
    return [m for m in range(1, 13) if m not in seen]


def no_payment_range_for_month(tax_year_end, month):
    """First and last day (ordinals) of a tax month, for a NoPaymentForPeriod range."""
    first = tax_month_start(*_calendar(tax_year_end, month))
    nxt = tax_month_start(*_calendar(tax_year_end, month + 1)) if month < 12 else \
        tax_month_start(tax_year_end, 4) + 0
    if month == 12:
        nxt = tax_month_start(tax_year_end, 4)   # 6 April: the day after the year ends is 5th + 1
    return first, nxt - 1


def _calendar(tax_year_end, month):
    cal = 3 + month
    year = tax_year_end - 1
    if cal > 12:
        cal -= 12
        year += 1
    return year, cal


def due_date_for_month(tax_year_end, month):
    """The 19th after the month end, as an ISO date string.  Electronic filers get the 22nd.

    We always file electronically, so it is the 22nd.  The 19th is only in the checklist text.
    """
    year, cal = _calendar(tax_year_end, month)
    cal += 1
    if cal > 12:
        cal = 1
        year += 1
    return "%04d-%02d-22" % (year, cal)


def final_eps_flags(summary):
    """What must be set on the last EPS of a year: 'final' and nothing in conflict with it."""
    problems = []
    if summary["final"] and summary["no_payment_from"] is not None:
        problems.append("final submission cannot also be a no-payment notice")
    if summary["scheme_ceased"] and not summary["ceased_date"]:
        problems.append("scheme ceased needs a date")
    return problems
