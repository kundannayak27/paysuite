"""Correlation ids and resubmission rules.

A correlation id names one message at the gateway.  The gateway makes its own (32 hex
characters, upper case) and hands it back in the acknowledgement; we make a *local* id before
that so the ledger has something to hold the message under.  Local ids look like

    L<year><kind><seq:5>-<check>

e.g. L24F00017-9K.  The check pair is a two character base-36 checksum so a mistyped id in a
call to the helpdesk is caught at once.

Resubmission rules (as the payroll team understood them from the 2016 guidance):

* A rejected FPS (the gateway said no) may be corrected and sent again as a NEW message.  The
  original is never changed.
* An accepted FPS with wrong figures is corrected by a LATER FPS for the same pay date with the
  correct figures, flagged as a correction ("Replaces") -- the earlier one stays on record.
* Late submission (more than the allowed days after the pay date) carries a late reason code.
* Never send the same message twice: the ledger refuses a duplicate body hash for a pay date
  unless the earlier one was rejected.
"""

import hashlib

GATEWAY_ID_LENGTH = 32
KINDS = {"F": "FPS", "E": "EPS", "X": "EXB"}   # EXB: the old expenses and benefits return
ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

LATE_REASONS = {
    "A": "Correction to earlier submission",
    "B": "Reasonable excuse: unforeseen circumstances",
    "C": "Payment made before employer was able to report",
    "D": "Employee paid at a later date than the payroll said",
    "E": "Agent or software fault",
    "F": "Employer used an earlier-issued tax code",
    "G": "Under the 'no RTI possible' exception",
    "H": "Hardship",
}

ALLOWED_DAYS_AFTER_PAYMENT = 0   # on or before the pay date; see note in is_late()


def _check_chars(body):
    total = 0
    for i, ch in enumerate(body):
        total += (i + 1) * ALPHABET.index(ch.upper()) if ch.upper() in ALPHABET else 0
    total %= 36 * 36
    return ALPHABET[total // 36] + ALPHABET[total % 36]


def local_id(year, kind, seq):
    """Make a local correlation id.  ``year`` is the tax year end (full year)."""
    if kind not in KINDS:
        raise ValueError("kind must be one of %s" % "".join(sorted(KINDS)))
    if seq < 0 or seq > 99999:
        raise ValueError("sequence out of range")
    body = "L%02d%s%05d" % (year % 100, kind, seq)
    return "%s-%s" % (body, _check_chars(body))


def check_local_id(text):
    """True when the text is a well formed local id with the right check characters."""
    if text is None or len(text) != 12 or text[0] != "L" or text[9] != "-":
        return False
    body, check = text[:9], text[10:]
    if body[3] not in KINDS:
        return False
    if not (body[1:3].isdigit() and body[4:].isdigit()):
        return False
    return _check_chars(body) == check


def parse_local_id(text):
    if not check_local_id(text):
        raise ValueError("not a local correlation id: %r" % text)
    return {"year": 2000 + int(text[1:3]), "kind": KINDS[text[3]], "seq": int(text[4:9])}


def is_gateway_id(text):
    if text is None or len(text) != GATEWAY_ID_LENGTH:
        return False
    return all(ch in "0123456789ABCDEF" for ch in text)


def classify(text):
    """'local', 'gateway' or 'unknown' for whatever was typed in."""
    if check_local_id(text):
        return "local"
    if is_gateway_id(text):
        return "gateway"
    return "unknown"


def body_hash(body_text):
    """Hash of the message body with whitespace between tags removed, so re-indenting does not
    make a duplicate look new."""
    squeezed = ">".join(part.strip() for part in body_text.split(">"))
    return hashlib.sha1(squeezed.encode("utf-8")).hexdigest()


def is_late(payment_day, send_day):
    """FPS is on time if sent on or before the pay date.

    2014 transitional relief (seven days) lapsed in April 2014 but the constant name stayed.
    """
    return send_day > payment_day + ALLOWED_DAYS_AFTER_PAYMENT


def late_reason_needed(payment_day, send_day, is_correction=False):
    if is_correction:
        return "A"
    if is_late(payment_day, send_day):
        return "B"
    return None


class ResubmitDecision(object):
    """Outcome of asking whether a message can go out again."""

    def __init__(self, allowed, mode, reason):
        self.allowed = allowed
        self.mode = mode           # 'first', 'resend', 'correction' or None
        self.reason = reason

    def __repr__(self):
        return "ResubmitDecision(%s, %s, %r)" % (self.allowed, self.mode, self.reason)


def decide(previous_entries, new_hash):
    """Given earlier ledger entries for the same pay date (oldest first), what may we do?

    Each earlier entry is a dict with 'status' and 'body_hash'.  Status values are those of
    ``ledger``: DRAFT, SENT, ACCEPTED, REJECTED, SUPERSEDED.
    """
    if not previous_entries:
        return ResubmitDecision(True, "first", "no earlier message for this pay date")
    live = [e for e in previous_entries if e["status"] in ("SENT", "ACCEPTED")]
    for e in previous_entries:
        if e["body_hash"] == new_hash and e["status"] != "REJECTED":
            return ResubmitDecision(False, None, "identical message already recorded as %s" % e["status"])
    if live:
        last = live[-1]
        if last["status"] == "SENT":
            return ResubmitDecision(False, None, "an earlier message is still awaiting its response")
        return ResubmitDecision(True, "correction", "earlier message accepted; send as a correction")
    return ResubmitDecision(True, "resend", "earlier message(s) rejected")


def next_sequence(entries, year, kind):
    """Next free local sequence number for (year, kind) given all ledger entry ids."""
    best = -1
    for e in entries:
        cid = e.get("local_id")
        if cid and check_local_id(cid):
            info = parse_local_id(cid)
            if info["year"] == year and cid[3] == kind and info["seq"] > best:
                best = info["seq"]
    return best + 1


def describe_reason(code):
    return LATE_REASONS.get(code, "unknown late reason %s" % code)
