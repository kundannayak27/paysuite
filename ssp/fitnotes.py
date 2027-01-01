"""Fit notes ("statement of fitness for work") and self certification.

Rules
  * days 1-7 of a spell: employee self-certifies, no fit note needed (SELF_CERT_DAYS, rates.py)
  * from day 8 a fit note must cover every calendar day; gaps are chased
  * a note is 'NOTFIT' (not fit for work) or 'MAYBE' (may be fit for work with adjustments).  A MAYBE note
    is treated as NOTFIT for SSP when the line manager records that the adjustments could not be made
    (the flag is on the note; the feed carries it as the 8th field)
  * a note can be issued after the dates it covers; we tolerate up to RETRO_LIMIT days and flag
    anything later for HR

Fit note feed line (comma separated):
    ref,employee,issued,from,to,kind,clinician[,adjust_refused]
    FN20160412-001,E1234,2016-04-12,2016-04-12,2016-04-25,NOTFIT,GP
"""

from paysuite.ssp.dayutil import parse_day, iter_days, span, fmt_day
from paysuite.ssp.rates import SELF_CERT_DAYS

KIND_NOTFIT = "NOTFIT"
KIND_MAYBE = "MAYBE"

CLINICIANS = ("GP", "HOSP", "NURSE", "PHYSIO", "OT", "PHARM")

RETRO_LIMIT = 28          # days a note may be issued after its start date without comment
MAX_NOTE_DAYS = 183       # six months, the longest a note can cover when the doctor gives a period

# lifecycle
S_ISSUED = "ISSUED"
S_RECEIVED = "RECEIVED"
S_ACCEPTED = "ACCEPTED"
S_REJECTED = "REJECTED"
S_SUPERSEDED = "SUPERSEDED"

_NEXT = {
    S_ISSUED: (S_RECEIVED,),
    S_RECEIVED: (S_ACCEPTED, S_REJECTED),
    S_ACCEPTED: (S_SUPERSEDED,),
    S_REJECTED: (),
    S_SUPERSEDED: (),
}


class FitNoteError(ValueError):
    pass


class FitNote(object):
    def __init__(self, ref, employee, issued, first, last, kind, clinician, adjust_refused=False):
        self.ref = ref
        self.employee = employee
        self.issued = issued
        self.first = first
        self.last = last
        self.kind = kind
        self.clinician = clinician
        self.adjust_refused = adjust_refused
        self.state = S_ISSUED
        self.log = []

    def advance(self, new_state, when=None):
        if new_state not in _NEXT[self.state]:
            raise FitNoteError("%s cannot go from %s to %s" % (self.ref, self.state, new_state))
        self.log.append((self.state, new_state, when))
        self.state = new_state

    def counts_as_notfit(self):
        if self.kind == KIND_NOTFIT:
            return True
        return self.adjust_refused

    def days(self):
        return span(self.first, self.last)

    def covers(self, day):
        return self.first <= day <= self.last

    def usable(self):
        return self.state in (S_ISSUED, S_RECEIVED, S_ACCEPTED)

    def retro_days(self):
        d = self.issued - self.first
        return d if d > 0 else 0

    def __repr__(self):
        return "<FitNote %s %s %s..%s %s>" % (self.ref, self.employee, fmt_day(self.first),
                                              fmt_day(self.last), self.kind)


def parse_fitnote_line(line):
    parts = [p.strip() for p in line.rstrip("\r\n").split(",")]
    if len(parts) not in (7, 8):
        raise FitNoteError("expected 7 or 8 fields, got %d" % len(parts))
    ref, emp, issued_t, from_t, to_t, kind, clin = parts[:7]
    issued, first, last = parse_day(issued_t), parse_day(from_t), parse_day(to_t)
    if issued is None or first is None or last is None:
        raise FitNoteError("bad date in %r" % line.strip())
    if last < first:
        raise FitNoteError("note %s ends before it starts" % ref)
    if last - first + 1 > MAX_NOTE_DAYS:
        raise FitNoteError("note %s covers more than %d days" % (ref, MAX_NOTE_DAYS))
    kind = kind.upper()
    if kind not in (KIND_NOTFIT, KIND_MAYBE):
        raise FitNoteError("unknown note kind %r" % kind)
    clin = clin.upper()
    if clin not in CLINICIANS:
        raise FitNoteError("unknown clinician code %r" % clin)
    refused = len(parts) == 8 and parts[7].upper() in ("Y", "1", "YES")
    return FitNote(ref, emp, issued, first, last, kind, clin, refused)


class FitNoteBook(object):
    def __init__(self):
        self.notes = {}
        self.by_ref = {}

    def add(self, note):
        if note.ref in self.by_ref:
            raise FitNoteError("duplicate fit note ref %s" % note.ref)
        self.by_ref[note.ref] = note
        self.notes.setdefault(note.employee, []).append(note)
        self.notes[note.employee].sort(key=lambda n: (n.first, n.ref))

    def for_employee(self, employee):
        return list(self.notes.get(employee, []))

    def covering(self, employee, day):
        for n in self.notes.get(employee, []):
            if n.usable() and n.covers(day) and n.counts_as_notfit():
                return n
        return None

    def overlaps(self, employee):
        """Pairs of usable notes for one employee whose dates overlap (a doctor re-issuing a note)."""
        rows = [n for n in self.for_employee(employee) if n.usable()]
        out = []
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                if rows[j].first <= rows[i].last and rows[i].first <= rows[j].last:
                    out.append((rows[i], rows[j]))
        return out

    def get(self, ref):
        return self.by_ref.get(ref)

    def __len__(self):
        return len(self.by_ref)


def needs_note_from(spell):
    """First day of the spell that needs a fit note, or None for a spell short enough not to."""
    if spell.length() <= SELF_CERT_DAYS:
        return None
    return spell.first + SELF_CERT_DAYS


def cover_gaps(spell, book):
    """[(first, last)] runs of days from day 8 of the spell with no fit note over them."""
    start = needs_note_from(spell)
    if start is None:
        return []
    gaps = []
    run_first = None
    for day in iter_days(start, spell.last):
        if book.covering(spell.employee, day) is None:
            if run_first is None:
                run_first = day
        else:
            if run_first is not None:
                gaps.append((run_first, day - 1))
                run_first = None
    if run_first is not None:
        gaps.append((run_first, spell.last))
    return gaps


def late_notes(book, employee):
    return [n for n in book.for_employee(employee) if n.retro_days() > RETRO_LIMIT]


def spell_cover_status(spell, book, as_of, warn_days=3):
    """'SELF', 'COVERED', 'GAP', 'MISSING' or 'EXPIRING'.

    SELF      short enough for self certification
    COVERED   every day from day 8 is covered
    GAP       some days from day 8 are covered, some not
    MISSING   nothing covers any day from day 8
    EXPIRING  covered, spell still open and the last note ends within warn_days of as_of
    """
    start = needs_note_from(spell)
    if start is None:
        return "SELF"
    gaps = cover_gaps(spell, book)
    total = span(start, spell.last)
    if gaps:
        gap_days = sum([g[1] - g[0] + 1 for g in gaps])
        if gap_days >= total:
            return "MISSING"
        return "GAP"
    if spell.open_ended:
        last_end = 0
        for n in book.for_employee(spell.employee):
            if n.usable() and n.counts_as_notfit() and n.last > last_end:
                last_end = n.last
        if last_end - as_of <= warn_days:
            return "EXPIRING"
    return "COVERED"


def chase_lines(spells, book, as_of):
    """Text lines for the chase list: one line per spell needing action."""
    lines = []
    for sp in spells:
        st = spell_cover_status(sp, book, as_of)
        if st in ("SELF", "COVERED"):
            continue
        if st == "EXPIRING":
            lines.append("%s: fit note about to run out (spell from %s)" % (sp.employee, fmt_day(sp.first)))
        else:
            gp = cover_gaps(sp, book)
            lines.append("%s: %s -- no note for %s" % (
                sp.employee, st.lower(), ", ".join(["%s..%s" % (fmt_day(a), fmt_day(b)) for a, b in gp])))
    return lines


def check_refs(spell, book):
    """Fit note refs quoted on the absence lines that are not in the book (loader typo or the
    note has not been keyed yet).  Returns the list of missing refs."""
    missing = []
    for ref in spell.fit_refs():
        if book.get(ref) is None:
            missing.append(ref)
    return missing


def accept_all_received(book, when):
    # month end clean-up: everything HR marked RECEIVED becomes ACCEPTED
    n = 0
    for ref in sorted(book.by_ref):
        note = book.by_ref[ref]
        if note.state == S_RECEIVED:
            note.advance(S_ACCEPTED, when)
            n += 1
    return n
