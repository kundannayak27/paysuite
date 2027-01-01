"""Letters and e-mail texts for absence events.

Plain string templates with ``%(name)s`` slots. ``render`` fills them, and a missing slot is an error
(better than a letter that says 'None'). The texts are the ones HR signed off in 2020 and again, with
small changes, in 2022; where the two versions are different both are kept and ``VERSION`` picks.
"""

from paysuite.absence import abs_types, states
from paysuite.core.dates import day_text

VERSION = 2022

_T2020 = {
    "approved": "Dear %(name)s,\n\nYour %(type)s request for %(range)s has been approved.\n\nRegards,\nPayroll and HR\n",
    "rejected": "Dear %(name)s,\n\nYour %(type)s request for %(range)s could not be approved: %(reason)s\n\nRegards,\nPayroll and HR\n",
    "query": "Dear %(name)s,\n\nYour manager has a question about your %(type)s request for %(range)s:\n  %(text)s\n\nPlease reply on the intranet.\n",
    "rtw_due": "Manager: a return-to-work interview is due for %(name)s by %(due)s.\n",
    "bradford": "Confidential. %(name)s has reached Bradford level %(level)s (score %(points)d).\n",
}

_T2022 = dict(_T2020)
_T2022.update({
    "approved": "Hello %(name)s,\n\nYour %(type)s for %(range)s is approved (%(hours)s hours).\n\nPayroll and HR\n",
    "rejected": "Hello %(name)s,\n\nWe could not approve your %(type)s for %(range)s.\nReason given: %(reason)s\nIf you would like to talk it through, ask your manager or HR.\n\nPayroll and HR\n",
    "balance": "Hello %(name)s,\n\nYou have %(left)s hours of leave left for %(year)d (%(taken)s booked).\n",
    "short_notice": "Manager: %(name)s asked for %(type)s on %(first)s with less than %(notice)d days' notice.\n",
    "evidence_missing": "%(name)s: %(what)s is still needed for the absence starting %(first)s.\n",
})

_SETS = {2020: _T2020, 2022: _T2022}


def templates(version=None):
    return _SETS[version or VERSION]


def render(kind, version=None, **slots):
    """Text for ``kind``. KeyError (with the missing slot) if a slot is not supplied."""
    tpl = templates(version).get(kind)
    if tpl is None:
        raise KeyError("no template called %r" % kind)
    return tpl % slots


def for_request(ledger, req, kind, **extra):
    """Fill the usual request slots from the ledger and render ``kind``."""
    emp = ledger.employee(req.employee)
    slots = {
        "name": emp.name,
        "type": abs_types.get_type(req.type_code).name.lower(),
        "range": range_text(req.first, req.last),
        "first": day_text(req.first),
        "hours": hours_text(req.hours),
        "reason": "",
        "text": req.query_text,
        "notice": req.type.notice_days,
    }
    slots.update(extra)
    return render(kind, **slots)


def decision_text(ledger, req):
    """Letter for the state the request is now in, or '' when no letter goes for that state."""
    if req.state == states.APPROVED:
        return for_request(ledger, req, "approved")
    if req.state == states.REJECTED:
        reason = req.history[-1][3] if req.history else ""
        return for_request(ledger, req, "rejected", reason=reason)
    if req.state == states.QUERIED:
        return for_request(ledger, req, "query", text=req.query_text)
    return ""


def subject_line(req):
    """Subject for the e-mail version; the intranet shows the same string in the inbox."""
    return "Absence %s: %s" % (req.rid, states.state_name(req.state))


def outbox(ledger, requests):
    """List of (employee number, subject, body) for requests whose state has a letter."""
    out = []
    for req in requests:
        body = decision_text(ledger, req)
        if body:
            out.append((req.employee, subject_line(req), body))
    return out

# ============================================================================================
# Text formatting helpers
# (was textfmt.py; moved here when the package was tidied)
# ============================================================================================
# Small formatting helpers. Hours are kept as hundredths of an hour (integers) throughout.


def hours_text(h100):
    """'7.50' for 750."""
    sign = "-" if h100 < 0 else ""
    h100 = abs(h100)
    return "%s%d.%02d" % (sign, h100 // 100, h100 % 100)


def days_text(d100):
    """Days held as hundredths: 150 -> '1.5'; 200 -> '2'."""
    whole, frac = divmod(abs(d100), 100)
    sign = "-" if d100 < 0 else ""
    if frac == 0:
        return "%s%d" % (sign, whole)
    if frac % 10 == 0:
        return "%s%d.%d" % (sign, whole, frac // 10)
    return "%s%d.%02d" % (sign, whole, frac)


def range_text(first, last):
    if first == last:
        return day_text(first)
    return "%s to %s" % (day_text(first), day_text(last))


def pad(text, width):
    text = str(text)
    if len(text) > width:
        return text[: width - 1] + "~"
    return text + " " * (width - len(text))


def table(rows, widths, head=None):
    """Fixed width text table. ``rows`` is a list of tuples; ``widths`` one number per column."""
    out = []
    if head:
        out.append(" ".join(pad(h, w) for h, w in zip(head, widths)).rstrip())
        out.append(" ".join("-" * w for w in widths))
    for row in rows:
        out.append(" ".join(pad(c, w) for c, w in zip(row, widths)).rstrip())
    return out


def ordinal(n):
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return "%d%s" % (n, suffix)


def plural(n, one, many=None):
    if n == 1:
        return "%d %s" % (n, one)
    return "%d %s" % (n, many or one + "s")
