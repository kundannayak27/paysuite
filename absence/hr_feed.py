"""Import of the weekly HR absence feed.

The HR system exports one line per absence:

    ref,staff,type,from,to,from_part,to_part,status,evidence

e.g.  ``H004512,E10234,HOLIDAY,2022/03/14,2022/03/18,,,A,N``

* ``ref`` -- HR's own reference; a ref we have already loaded is skipped
* ``staff`` -- staff number ('E' + 4-6 digits, upper case)
* ``type`` -- anything ``abs_types.from_feed_code`` understands
* dates -- YYYY-MM-DD, YYYY/MM/DD or DD/MM/YYYY (the feed changed format in 2020 and the old files
  are still re-sent from time to time)
* ``from_part``/``to_part`` -- blank, AM or PM
* ``status`` -- A approved, P pending, R rejected, C cancelled, T taken
* ``evidence`` -- Y or N

Lines starting with '#' are comments; a line that is only commas is ignored.  A short or malformed
line does not stop the run: it goes to ``Report.rejects`` with the line number and a reason.

``read_lines`` is a generator so a big file does not have to be held in memory; ``load`` drives it.
"""

import re

from paysuite.absence import abs_types, states
from paysuite.absence.states import AbsenceError, FeedError, OverlapError
from paysuite.absence.requests import RequestBook
from paysuite.absence.store import parse_day
from paysuite.absence import entitlement

_STAFF_RE = re.compile(r"^E[0-9]{4,6}$")

STATUS_MAP = {
    "A": states.APPROVED,
    "P": states.SUBMITTED,
    "R": states.REJECTED,
    "C": states.CANCELLED,
    "T": states.TAKEN,
}

_PART_MAP = {"": states.FULL_DAY, "AM": states.AM_ONLY, "PM": states.PM_ONLY}


class FeedLine(object):
    """A parsed line, before it is turned into a request."""

    def __init__(self, number, ref, staff, type_code, first, last, part_first, part_last, status, evidence):
        self.number = number
        self.ref = ref
        self.staff = staff
        self.type_code = type_code
        self.first = first
        self.last = last
        self.part_first = part_first
        self.part_last = part_last
        self.status = status
        self.evidence = evidence

    def __repr__(self):
        return "<FeedLine %d %s %s>" % (self.number, self.ref, self.staff)


class Report(object):
    def __init__(self):
        self.loaded = []        # request ids
        self.skipped = []       # (line, ref, why) -- duplicates and no-ops
        self.rejects = []       # (line, text, why)
        self.warnings = []

    def total_lines(self):
        return len(self.loaded) + len(self.skipped) + len(self.rejects)

    def summary(self):
        return "%d loaded, %d skipped, %d rejected" % (len(self.loaded), len(self.skipped), len(self.rejects))

    def lines(self):
        out = [self.summary()]
        for n, text, why in self.rejects:
            out.append("  line %d: %s  [%s]" % (n, why, text[:40]))
        for n, ref, why in self.skipped:
            out.append("  line %d: skipped %s (%s)" % (n, ref, why))
        for w in self.warnings:
            out.append("  warning: " + w)
        return out


def _split(text):
    """Split one feed line. Fields may be double-quoted (names with commas never appear, but notes do)."""
    fields = []
    cur = []
    quoted = False
    for ch in text:
        if ch == '"':
            quoted = not quoted
        elif ch == "," and not quoted:
            fields.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    fields.append("".join(cur).strip())
    return fields


def parse_line(number, text):
    """FeedLine for a good line; raises FeedError with a short reason for a bad one."""
    fields = _split(text)
    if len(fields) < 8:
        raise FeedError("too few fields", got=len(fields))
    ref, staff, raw_type, raw_from, raw_to = fields[:5]
    part_from, part_to = fields[5].upper(), fields[6].upper()
    status = fields[7].upper()
    evidence = len(fields) > 8 and fields[8].upper() == "Y"
    if not ref:
        raise FeedError("missing ref")
    staff = staff.upper()
    if not _STAFF_RE.match(staff):
        raise FeedError("bad staff number", staff=staff)
    code = abs_types.from_feed_code(raw_type)
    if code is None:
        raise FeedError("unknown absence type", type=raw_type)
    first = parse_day(raw_from)
    last = parse_day(raw_to) if raw_to else first
    if first is None or last is None:
        raise FeedError("bad date")
    if last < first:
        raise FeedError("ends before it starts")
    if part_from not in _PART_MAP or part_to not in _PART_MAP:
        raise FeedError("bad day part")
    if status not in STATUS_MAP:
        raise FeedError("bad status", status=status)
    return FeedLine(number, ref, staff, code, first, last, _PART_MAP[part_from], _PART_MAP[part_to],
                    status, evidence)


def read_lines(text):
    """Generator of (line number, raw line) for lines that carry data."""
    for n, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.replace(",", "") == "":
            continue
        if n == 1 and stripped.lower().startswith("ref,"):
            continue       # header row added by the 2021 export
        yield n, stripped


def parsed(text, report):
    """Generator of FeedLine; bad lines go to ``report.rejects`` and are not yielded."""
    for n, raw in read_lines(text):
        try:
            yield parse_line(n, raw)
        except FeedError as exc:
            report.rejects.append((n, raw, exc.message))


def load(ledger, text, existing_refs=None):
    """Load a feed into ``ledger``. Returns a Report.

    ``existing_refs`` is a set of HR refs already loaded; it is updated in place so the caller can
    carry it from one run to the next.  Requests are added in the state the feed gives, without going
    through the workflow -- HR has already decided.
    """
    refs = existing_refs if existing_refs is not None else set()
    book = RequestBook(ledger)
    report = Report()
    batch = list(parsed(text, report))
    batch.sort(key=lambda fl: (fl.first, fl.number))
    for fl in batch:
        if fl.ref in refs:
            report.skipped.append((fl.number, fl.ref, "already loaded"))
            continue
        emp = ledger.employee(fl.staff)
        if emp is None:
            report.rejects.append((fl.number, fl.ref, "unknown employee " + fl.staff))
            continue
        try:
            req = book.build(fl.staff, fl.type_code, fl.first, fl.last, fl.part_first, fl.part_last,
                             states.SRC_HRFEED, "HR " + fl.ref)
        except AbsenceError as exc:
            report.rejects.append((fl.number, fl.ref, exc.message))
            continue
        req.state = STATUS_MAP[fl.status]
        req.evidence = fl.evidence
        req.history.append((req.state, "HRFEED", states.ROLE_SYSTEM, "imported " + fl.ref))
        try:
            book.add(req)
        except OverlapError:
            report.skipped.append((fl.number, fl.ref, "overlaps an existing request"))
            continue
        refs.add(fl.ref)
        report.loaded.append(req.rid)
        if req.type.requires_evidence(req.run_days) and not req.evidence:
            report.warnings.append("%s: %s of %d days has no evidence" % (fl.ref, req.type.name, req.run_days))
    return report


def reconcile(ledger, text):
    """Compare a feed with what is already in the ledger without changing it.

    Returns (missing_here, extra_here): HR refs in the feed we do not hold, and requests we hold from
    the feed that are not in this file.
    """
    held = {}
    for req in ledger.requests:
        if req.source == states.SRC_HRFEED and req.note.startswith("HR "):
            held[req.note[3:]] = req
    in_file = {}
    scratch = Report()
    for fl in parsed(text, scratch):
        in_file[fl.ref] = fl
    missing = sorted(r for r in in_file if r not in held)
    extra = sorted(r for r in held if r not in in_file)
    return missing, extra


def convert_pre2021(text, ledger_year):
    """Re-date pre-2021 leave-year files, which counted April to March, into calendar-year terms.

    Only the 'status' and the leave-year label are touched; dates are as given. Returns the number of
    lines in the file that fall in the April-March year labelled ``ledger_year`` and the list of those
    that cross the 31 December boundary (these need splitting by hand).
    """
    lo, hi = entitlement.legacy_year_bounds(ledger_year)
    inside = 0
    crossing = []
    for n, raw in read_lines(text):
        try:
            fl = parse_line(n, raw)
        except FeedError:
            continue
        if fl.first >= lo and fl.last <= hi:
            inside += 1
        start_year = entitlement.leave_year_of(fl.first)
        end_year = entitlement.leave_year_of(fl.last)
        if start_year != end_year:
            crossing.append(fl.ref)
    return inside, crossing


def export_line(req):
    """The reverse of ``parse_line`` for one request. Used for the weekly return file to HR."""
    inverse = dict((v, k) for k, v in STATUS_MAP.items())
    part_names = {states.FULL_DAY: "", states.AM_ONLY: "AM", states.PM_ONLY: "PM"}
    ref = req.note[3:] if req.note.startswith("HR ") else req.rid
    from paysuite.core.dates import day_text
    return ",".join([ref, req.employee, req.type_code, day_text(req.first), day_text(req.last),
                     part_names[req.part_first], part_names[req.part_last], inverse.get(req.state, "P"),
                     "Y" if req.evidence else "N"])


def export_text(ledger, since_day=None):
    """All requests (or those starting on/after ``since_day``) as a feed file, oldest first."""
    rows = [r for r in ledger.requests if since_day is None or r.first >= since_day]
    rows.sort(key=lambda r: (r.first, r.rid))
    return "\n".join(export_line(r) for r in rows) + ("\n" if rows else "")
