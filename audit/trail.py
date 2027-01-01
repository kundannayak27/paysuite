"""The audit trail: an append-only list of records, each chained to the one before by hash.

Written for the 2017 audit and rewritten in 2019 (see trailio for the file format). The trail is a
tuple of namedtuples; every operation returns a new trail rather than changing the old one. That was
a deliberate choice -- the first version had a list that two report jobs appended to at once.

    trail = new_trail("2023-P07")
    trail = append(trail, "2023-10-13 16:02", "jsmith", EV_RUN_CLOSE, "run:2023-P07", "closed")
    problems = verify(trail)       # [] when the chain is sound
"""

from collections import namedtuple

from paysuite.audit.constants import (
    ALL_EVENTS, GENESIS, LEGACY_EVENT_NAMES, MAX_TEXT, clip,
)
from paysuite.audit.hashing import chain_hash, chain_hash_v0, is_hex64
from paysuite.core.dates import parse_stamp

Record = namedtuple("Record", "seq stamp actor kind subject detail prev digest")
Trail = namedtuple("Trail", "name records")
Problem = namedtuple("Problem", "seq code text")

# problem codes
P_SEQ = "SEQ"
P_PREV = "PREV"
P_DIGEST = "DIGEST"
P_ORDER = "ORDER"
P_KIND = "KIND"
P_STAMP = "STAMP"
P_FORMAT = "FORMAT"

_ESCAPES = (("\\", "\\\\"), ("|", "\\p"), ("\n", "\\n"), ("\t", "\\t"))


class TrailError(Exception):
    pass


def _esc(text):
    for raw, coded in _ESCAPES:
        text = text.replace(raw, coded)
    return text


def _unesc(text):
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            out.append({"\\": "\\", "p": "|", "n": "\n", "t": "\t"}.get(nxt, nxt))
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def body_text(seq, stamp, actor, kind, subject, detail):
    """The text a record's hash is taken over. Field order must never change."""
    return "|".join([str(seq), stamp, _esc(actor), kind, _esc(subject), _esc(detail)])


def new_trail(name):
    return Trail(name, ())


def last_digest(trail):
    if not trail.records:
        return GENESIS
    return trail.records[-1].digest


def next_seq(trail):
    return len(trail.records) + 1


def make_record(trail, stamp, actor, kind, subject, detail=""):
    """Build the record that would come next, without adding it."""
    if parse_stamp(stamp) is None:
        raise TrailError("bad stamp %r" % (stamp,))
    if kind not in ALL_EVENTS:
        raise TrailError("unknown event kind %r" % (kind,))
    if not actor:
        raise TrailError("a record needs an actor")
    if trail.records:
        if parse_stamp(stamp) < parse_stamp(trail.records[-1].stamp):
            raise TrailError("stamp %s is earlier than the last record (%s)" % (
                stamp, trail.records[-1].stamp))
    seq = next_seq(trail)
    detail = clip(detail, MAX_TEXT)
    prev = last_digest(trail)
    digest = chain_hash(prev, body_text(seq, stamp, actor, kind, subject, detail))
    return Record(seq, stamp, actor, kind, subject, detail, prev, digest)


def append(trail, stamp, actor, kind, subject, detail=""):
    """New trail with one more record on the end."""
    rec = make_record(trail, stamp, actor, kind, subject, detail)
    return Trail(trail.name, trail.records + (rec,))


def append_many(trail, items):
    """items: iterable of (stamp, actor, kind, subject, detail) tuples."""
    for item in items:
        trail = append(trail, *item)
    return trail


def _body_of(rec):
    return body_text(rec.seq, rec.stamp, rec.actor, rec.kind, rec.subject, rec.detail)


def verify(trail, allow_v0=True):
    """List of Problem for a trail. Empty when the chain, the numbering and the order all hold."""
    found = []
    prev = GENESIS
    last_minutes = None
    for idx, rec in enumerate(trail.records):
        want = idx + 1
        if rec.seq != want:
            found.append(Problem(rec.seq, P_SEQ, "expected %d" % want))
        if rec.prev != prev:
            found.append(Problem(rec.seq, P_PREV, "chain broken before this record"))
        if not is_hex64(rec.digest):
            found.append(Problem(rec.seq, P_FORMAT, "digest is not 64 hex digits"))
        else:
            expect = chain_hash(rec.prev, _body_of(rec))
            if expect != rec.digest:
                if allow_v0 and chain_hash_v0(rec.prev, _body_of(rec)) == rec.digest:
                    pass
                else:
                    found.append(Problem(rec.seq, P_DIGEST, "record has been altered"))
        minutes = parse_stamp(rec.stamp)
        if minutes is None:
            found.append(Problem(rec.seq, P_STAMP, "bad stamp %r" % rec.stamp))
        else:
            if last_minutes is not None and minutes < last_minutes:
                found.append(Problem(rec.seq, P_ORDER, "stamp goes backwards"))
            last_minutes = minutes
        if rec.kind not in ALL_EVENTS:
            found.append(Problem(rec.seq, P_KIND, "unknown kind %r" % rec.kind))
        # carry the stored digest forward, so one bad record is reported once and not for the rest
        prev = rec.digest
    return found


def is_sound(trail):
    return not verify(trail)


def first_bad(trail):
    """Sequence number of the first record that fails, or None."""
    problems = verify(trail)
    if not problems:
        return None
    return min(p.seq for p in problems)


def select(trail, kind=None, actor=None, subject_prefix=None, since=None, until=None):
    """Records matching every given filter. ``since``/``until`` are stamp texts, inclusive."""
    lo = parse_stamp(since) if since else None
    hi = parse_stamp(until) if until else None
    out = []
    for rec in trail.records:
        if kind is not None and rec.kind != kind:
            continue
        if actor is not None and rec.actor != actor:
            continue
        if subject_prefix is not None and not rec.subject.startswith(subject_prefix):
            continue
        minutes = parse_stamp(rec.stamp)
        if lo is not None and minutes < lo:
            continue
        if hi is not None and minutes > hi:
            continue
        out.append(rec)
    return out


def actors(trail):
    seen = []
    for rec in trail.records:
        if rec.actor not in seen:
            seen.append(rec.actor)
    return sorted(seen)


def subjects(trail, kind=None):
    seen = {}
    for rec in trail.records:
        if kind is None or rec.kind == kind:
            seen[rec.subject] = seen.get(rec.subject, 0) + 1
    return seen


def history_of(trail, subject):
    """All records about one subject, oldest first."""
    return [rec for rec in trail.records if rec.subject == subject]


def tally_by_kind(trail):
    counts = {}
    for rec in trail.records:
        counts[rec.kind] = counts.get(rec.kind, 0) + 1
    return counts


def span(trail):
    """(first stamp, last stamp) or (None, None) for an empty trail."""
    if not trail.records:
        return (None, None)
    return (trail.records[0].stamp, trail.records[-1].stamp)


def head(trail):
    """The pair a reader needs to pin the trail: (record count, last digest)."""
    return (len(trail.records), last_digest(trail))


def extends(older_head, trail):
    """True if ``trail`` still contains the record the older head pointed at.

    Used by the nightly job: it stores the head after each run and checks tomorrow's trail still
    carries it, which catches a trail that has been cut back and re-grown.
    """
    count, digest = older_head
    if count == 0:
        return True
    if len(trail.records) < count:
        return False
    return trail.records[count - 1].digest == digest


def truncate_to(trail, count):
    """Trail cut to its first ``count`` records. For tests of ``extends`` and for restores."""
    return Trail(trail.name, trail.records[:count])


def merge_by_stamp(first, second, name=None):
    """Interleave two trails by stamp into a *new* chain (the old digests are discarded).

    Only for the combined auditor view; the result is never written back as a trail of record.
    """
    items = [(r.stamp, r.actor, r.kind, r.subject, r.detail) for r in first.records]
    items += [(r.stamp, r.actor, r.kind, r.subject, r.detail) for r in second.records]
    items.sort(key=lambda it: (parse_stamp(it[0]), it[1], it[2]))
    return append_many(new_trail(name or first.name + "+" + second.name), items)


def normalise_kind(text):
    """Map an old event spelling to the current one; unknown text comes back unchanged."""
    return LEGACY_EVENT_NAMES.get(text, text)


def record_from_fields(fields):
    """Record from a list of eight text fields in file order (seq, stamp, actor, kind, subject,
    detail, prev, digest). Escapes are undone here."""
    if len(fields) != 8:
        raise TrailError("expected 8 fields, got %d" % len(fields))
    try:
        seq = int(fields[0])
    except ValueError:
        raise TrailError("bad sequence %r" % fields[0])
    return Record(seq, fields[1], _unesc(fields[2]), normalise_kind(fields[3]), _unesc(fields[4]),
                  _unesc(fields[5]), fields[6], fields[7])


def fields_from_record(rec):
    return [str(rec.seq), rec.stamp, _esc(rec.actor), rec.kind, _esc(rec.subject), _esc(rec.detail),
            rec.prev, rec.digest]


def describe(rec):
    return "#%d %s %-10s %-16s %s %s" % (rec.seq, rec.stamp, rec.actor, rec.kind, rec.subject,
                                         rec.detail)


def summary_lines(trail):
    """A few lines for the top of an auditor pack."""
    first, last = span(trail)
    lines = ["trail %s: %d records" % (trail.name, len(trail.records))]
    if first:
        lines.append("from %s to %s" % (first, last))
    for kind, n in sorted(tally_by_kind(trail).items()):
        lines.append("  %-18s %5d" % (kind, n))
    bad = verify(trail)
    lines.append("chain: %s" % ("sound" if not bad else "%d problem(s), first at #%d" % (
        len(bad), min(p.seq for p in bad))))
    return lines


# ---- a small query language ------------------------------------------------------------------

Term = namedtuple("Term", "field op value")

FIELDS = ("seq", "stamp", "actor", "kind", "subject", "detail")
OPS = ("!=", "=", "~")


class QueryError(Exception):
    pass


def _split_term(text):
    for op in OPS:
        pos = text.find(op)
        if pos > 0:
            return text[:pos], op, text[pos + len(op):]
    raise QueryError("cannot read term %r" % text)


def _stamp(text, end):
    """Full stamp for a bare date: 00:00 for a start, 23:59 for an end."""
    if len(text) == 10:
        text += " 23:59" if end else " 00:00"
    stamp = parse_stamp(text)
    if stamp is None:
        raise QueryError("bad date %r" % text)
    return stamp


def parse_query(text):
    terms = []
    for word in text.split():
        field, op, value = _split_term(word)
        if field in ("since", "until"):
            if op != "=":
                raise QueryError("%s takes =" % field)
            _stamp(value, field == "until")
        elif field not in FIELDS:
            raise QueryError("unknown field %r" % field)
        terms.append(Term(field, op, value))
    return terms


def _matches(rec, term):
    if term.field == "since":
        return parse_stamp(rec.stamp) >= _stamp(term.value, False)
    if term.field == "until":
        return parse_stamp(rec.stamp) <= _stamp(term.value, True)
    have = str(getattr(rec, term.field))
    if term.op == "=":
        return have == term.value
    if term.op == "!=":
        return have != term.value
    return term.value.lower() in have.lower()


def run_query(trail, text):
    """Records matching the query text."""
    terms = parse_query(text)
    return [rec for rec in trail.records if all(_matches(rec, t) for t in terms)]


def count_query(trail, text):
    return len(run_query(trail, text))


def first_match(trail, text):
    found = run_query(trail, text)
    return found[0] if found else None


def last_match(trail, text):
    found = run_query(trail, text)
    return found[-1] if found else None


def group_matches(trail, text, field):
    """{value of field: how many} among the matches."""
    if field not in FIELDS:
        raise QueryError("unknown field %r" % field)
    out = {}
    for rec in run_query(trail, text):
        key = str(getattr(rec, field))
        out[key] = out.get(key, 0) + 1
    return out


def query_lines(trail, text, limit=None):
    found = run_query(trail, text)
    if limit is not None:
        found = found[:limit]
    return [describe(r) for r in found]


def explain_query(text):
    """The query as the parser read it, one term to a line (for when the answer looks wrong)."""
    out = []
    for t in parse_query(text):
        out.append("%-8s %-2s %s" % (t.field, t.op, t.value))
    return out


def between_events(trail, first_text, second_text):
    """Records strictly between the first match of one query and the next match of another."""
    a = first_match(trail, first_text)
    if a is None:
        return []
    out = []
    for rec in trail.records:
        if rec.seq <= a.seq:
            continue
        if _all(rec, parse_query(second_text)):
            break
        out.append(rec)
    return out


def _all(rec, terms):
    return all(_matches(rec, t) for t in terms)
