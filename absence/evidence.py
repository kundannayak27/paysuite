"""Self-certification and medical evidence for sickness and jury service.

Rules in force:
  * sickness up to 7 calendar days: the employee self-certifies (form SC1, signed on return)
  * longer than 7 days: a fit note from the GP is needed, covering the whole of the absence
  * jury service: the court summons letter must be on file before the first day is paid (after day 1)
  * a fit note may say 'may be fit for work with adjustments'; the manager then has to reply within 5
    working days (``ADJUSTMENT_REPLY_DAYS``)

Evidence objects are kept on the ledger in a plain list that this module adds to lazily
(``ledger.evidence``) -- the Ledger class does not know about them, which is why they are not in the
snapshot dump.
"""

from paysuite.absence import abs_types, states
from paysuite.absence.states import AbsenceError
from paysuite.core.dates import day_text

SELF_CERT_LIMIT = 7
ADJUSTMENT_REPLY_DAYS = 5

KIND_SELF = "SC1"
KIND_FIT_NOTE = "FIT"
KIND_FIT_ADJ = "FITADJ"     # fit note with adjustments
KIND_COURT = "COURT"

_KINDS = (KIND_SELF, KIND_FIT_NOTE, KIND_FIT_ADJ, KIND_COURT)


class EvidenceError(AbsenceError):
    code = "ABS070"


class Evidence(object):
    def __init__(self, rid, kind, covers_first, covers_last, received_on, reference=""):
        if kind not in _KINDS:
            raise EvidenceError("unknown evidence kind", kind=kind)
        if covers_last < covers_first:
            raise EvidenceError("evidence ends before it starts")
        self.rid = rid
        self.kind = kind
        self.first = covers_first
        self.last = covers_last
        self.received_on = received_on
        self.reference = reference
        self.reply_due = None
        self.replied = False

    def covers(self, first, last):
        return self.first <= first and self.last >= last

    def __repr__(self):
        return "<Evidence %s %s %s..%s>" % (self.rid, self.kind, day_text(self.first), day_text(self.last))


def _store(ledger):
    if not hasattr(ledger, "evidence"):
        ledger.evidence = []
    return ledger.evidence


def required_kind(req):
    """Which kind of evidence ``req`` needs, or None."""
    code = req.type_code
    if code == abs_types.SICK:
        return KIND_SELF if req.run_days <= SELF_CERT_LIMIT else KIND_FIT_NOTE
    if code == abs_types.JURY:
        return KIND_COURT
    return None


def add(ledger, req, kind, first, last, received_on, reference="", working_days_fn=None):
    """Record evidence against a request. Returns the Evidence.

    ``working_days_fn(first, last)`` gives the number of working days; only used for the reply
    deadline of an adjustments note. Without it calendar days are used (the old behaviour).
    """
    ev = Evidence(req.rid, kind, first, last, received_on, reference)
    if kind == KIND_FIT_ADJ:
        if working_days_fn is None:
            ev.reply_due = received_on + ADJUSTMENT_REPLY_DAYS
        else:
            d = received_on
            left = ADJUSTMENT_REPLY_DAYS
            while left:
                d += 1
                if working_days_fn(d, d):
                    left -= 1
            ev.reply_due = d
    _store(ledger).append(ev)
    req.evidence = True
    return ev


def for_request(ledger, rid):
    return [e for e in _store(ledger) if e.rid == rid]


def satisfied(ledger, req):
    """True when the evidence on file is enough for the request as it now stands."""
    need = required_kind(req)
    if need is None:
        return True
    have = for_request(ledger, req.rid)
    if need == KIND_SELF:
        # a fit note also satisfies a short absence; a court letter does not
        return any(e.kind in (KIND_SELF, KIND_FIT_NOTE, KIND_FIT_ADJ) for e in have)
    if need == KIND_FIT_NOTE:
        return any(e.kind in (KIND_FIT_NOTE, KIND_FIT_ADJ) and e.covers(req.first, req.last) for e in have)
    if need == KIND_COURT:
        return any(e.kind == KIND_COURT for e in have)
    return False


def gaps(ledger, req):
    """Days of a long sickness request not covered by any fit note: list of (first, last) ranges."""
    if req.type_code != abs_types.SICK or req.run_days <= SELF_CERT_LIMIT:
        return []
    notes = sorted((e for e in for_request(ledger, req.rid) if e.kind in (KIND_FIT_NOTE, KIND_FIT_ADJ)),
                   key=lambda e: e.first)
    out = []
    cursor = req.first
    for note in notes:
        if note.first > cursor:
            out.append((cursor, min(note.first - 1, req.last)))
        cursor = max(cursor, note.last + 1)
        if cursor > req.last:
            break
    if cursor <= req.last:
        out.append((cursor, req.last))
    return out


def missing_report(ledger, today):
    """Requests that need evidence and have not got enough, once their evidence is due.

    Sickness: due from the day after the self-certification limit (day 8). Jury: due the day after the
    first day. Returns list of (rid, employee, what's missing).
    """
    out = []
    for req in ledger.requests:
        if req.state not in states.OFF_STATES:
            continue
        need = required_kind(req)
        if need is None:
            continue
        if need == KIND_COURT and req.first + 1 > today:
            continue
        if need == KIND_FIT_NOTE and req.first + SELF_CERT_LIMIT > today:
            continue
        if need == KIND_SELF and req.last >= today:
            continue
        if not satisfied(ledger, req):
            if need == KIND_FIT_NOTE and gaps(ledger, req):
                g = gaps(ledger, req)[0]
                out.append((req.rid, req.employee, "fit note from %s" % day_text(g[0])))
            else:
                out.append((req.rid, req.employee, need))
    return sorted(out)


def adjustments_awaiting_reply(ledger, today):
    """Fit notes with adjustments where the manager has not replied; (evidence, days overdue or 0)."""
    out = []
    for e in _store(ledger):
        if e.kind == KIND_FIT_ADJ and not e.replied:
            late = max(0, today - e.reply_due)
            out.append((e, late))
    return sorted(out, key=lambda t: (-t[1], t[0].rid))


def mark_replied(ledger, rid):
    n = 0
    for e in for_request(ledger, rid):
        if e.kind == KIND_FIT_ADJ and not e.replied:
            e.replied = True
            n += 1
    if n == 0:
        raise EvidenceError("nothing awaiting reply", rid=rid)
    return n
