"""The submission ledger.

One entry per message we built.  The ledger is the only record of what went to the gateway:
the XML itself is kept next to it in a folder by the clerk (see ``entry_filename``).  It is held
in memory and read or written only when ``load`` / ``save`` are called.

File format (one line per entry, '|' separated, written by ``save``):

    local_id|kind|pay_day|status|body_hash|gateway_id|sent_stamp|response_code|replaces|note

Notes may not contain '|' (it is turned into '/').  Lines starting '#' are comments.  The
format has been the same since 2015 so old ledgers still load; the ``replaces`` column was
added in 2017 and is absent in older lines -- ``load`` copes.
"""

from paysuite.core.dates import day_text
from paysuite.returns import correlation

STATUSES = ("DRAFT", "SENT", "ACCEPTED", "REJECTED", "SUPERSEDED")
FIELDS = ["local_id", "kind", "pay_day", "status", "body_hash", "gateway_id",
          "sent_stamp", "response_code", "replaces", "note"]

# allowed status moves
_MOVES = {
    "DRAFT": ("SENT",),
    "SENT": ("ACCEPTED", "REJECTED"),
    "ACCEPTED": ("SUPERSEDED",),
    "REJECTED": (),
    "SUPERSEDED": (),
}

# the codes the clerk copies from the gateway response (not exhaustive)
RESPONSE_CODES = {
    "0": "accepted",
    "1000": "schema error",
    "1001": "authentication failed",
    "2002": "duplicate message",
    "3101": "employer reference not recognised",
    "3220": "NINO not recognised",
    "3412": "tax code not valid for the year",
    "4001": "late submission",
}


class LedgerError(Exception):
    pass


class Entry(object):
    def __init__(self, local_id, kind, pay_day, body_hash, status="DRAFT", note=""):
        self.local_id = local_id
        self.kind = kind
        self.pay_day = pay_day
        self.status = status
        self.body_hash = body_hash
        self.gateway_id = ""
        self.sent_stamp = ""
        self.response_code = ""
        self.replaces = ""
        self.note = note.replace("|", "/")

    def as_dict(self):
        return {name: getattr(self, name) for name in FIELDS}

    def to_line(self):
        values = []
        for name in FIELDS:
            v = getattr(self, name)
            values.append("" if v is None else str(v))
        return "|".join(values)

    @classmethod
    def from_line(cls, line):
        parts = line.rstrip("\n").split("|")
        while len(parts) < len(FIELDS):
            parts.append("")        # pre-2017 lines had no 'replaces'; pre-2015 had no note
        if len(parts) > len(FIELDS):
            parts = parts[: len(FIELDS) - 1] + ["|".join(parts[len(FIELDS) - 1:])]
        # the older files put 'replaces' after the note-less status; accept both orders by name
        e = cls(parts[0], parts[1], int(parts[2]) if parts[2] else 0, parts[4], parts[3], parts[9])
        e.gateway_id = parts[5]
        e.sent_stamp = parts[6]
        e.response_code = parts[7]
        e.replaces = parts[8]
        return e

    def __repr__(self):
        return "Entry(%s %s %s)" % (self.local_id, self.kind, self.status)


class Ledger(object):
    def __init__(self):
        self._entries = []

    def __len__(self):
        return len(self._entries)

    def entries(self):
        return list(self._entries)

    def for_pay_day(self, pay_day, kind=None):
        return [e for e in self._entries
                if e.pay_day == pay_day and (kind is None or e.kind == kind)]

    def get(self, local_id):
        for e in self._entries:
            if e.local_id == local_id:
                return e
        raise LedgerError("no entry %s" % local_id)

    def _dict_view(self, entries):
        return [e.as_dict() for e in entries]

    def add_draft(self, tax_year_end, kind, pay_day, body_text, note=""):
        """Record a new message.  Refuses a duplicate (see correlation.decide)."""
        h = correlation.body_hash(body_text)
        earlier = self.for_pay_day(pay_day, kind)
        decision = correlation.decide(self._dict_view(earlier), h)
        if not decision.allowed:
            raise LedgerError(decision.reason)
        seq = correlation.next_sequence(self._dict_view(self._entries), tax_year_end, kind)
        entry = Entry(correlation.local_id(tax_year_end, kind, seq), kind, pay_day, h, note=note)
        if decision.mode == "correction":
            prior = [e for e in earlier if e.status == "ACCEPTED"]
            if prior:
                entry.replaces = prior[-1].local_id
        self._entries.append(entry)
        return entry

    def _move(self, entry, new_status):
        if new_status not in _MOVES[entry.status]:
            raise LedgerError("cannot go from %s to %s" % (entry.status, new_status))
        entry.status = new_status

    def mark_sent(self, local_id, stamp_text):
        e = self.get(local_id)
        self._move(e, "SENT")
        e.sent_stamp = stamp_text
        return e

    def record_response(self, local_id, gateway_id, code):
        """The clerk types in what the gateway answered.  Code '0' means accepted."""
        e = self.get(local_id)
        if gateway_id and not correlation.is_gateway_id(gateway_id):
            raise LedgerError("gateway id must be 32 hex characters")
        e.gateway_id = gateway_id or ""
        e.response_code = str(code)
        if str(code) == "0":
            self._move(e, "ACCEPTED")
            if e.replaces:
                old = self.get(e.replaces)
                self._move(old, "SUPERSEDED")
        else:
            self._move(e, "REJECTED")
        return e

    def outstanding(self):
        """Entries sent and not yet answered, oldest first."""
        return [e for e in self._entries if e.status == "SENT"]

    def unsent(self):
        return [e for e in self._entries if e.status == "DRAFT"]

    def live_for_pay_day(self, pay_day, kind="F"):
        """The entry that counts for a pay date: the last accepted, if any."""
        live = [e for e in self.for_pay_day(pay_day, kind) if e.status == "ACCEPTED"]
        return live[-1] if live else None

    def status_counts(self):
        counts = {}
        for e in self._entries:
            counts[e.status] = counts.get(e.status, 0) + 1
        return counts

    def pay_days_without_accepted(self, kind="F"):
        days = sorted(set(e.pay_day for e in self._entries if e.kind == kind))
        return [d for d in days if self.live_for_pay_day(d, kind) is None]

    # --- file ------------------------------------------------------------------------------

    def save(self, path):
        with open(path, "w") as fh:
            fh.write("# paysuite returns ledger\n")
            fh.write("# %s\n" % "|".join(FIELDS))
            for e in self._entries:
                fh.write(e.to_line() + "\n")

    @classmethod
    def load(cls, path):
        led = cls()
        with open(path) as fh:
            for line in fh:
                if not line.strip() or line.startswith("#"):
                    continue
                e = Entry.from_line(line)
                if e.status not in STATUSES:
                    raise LedgerError("bad status %r in ledger line" % e.status)
                led._entries.append(e)
        return led


def entry_filename(entry):
    """Name of the file the clerk keeps the XML under."""
    return "%s_%s_%s.xml" % (day_text(entry.pay_day).replace("-", ""), entry.kind, entry.local_id)


def explain_code(code):
    return RESPONSE_CODES.get(str(code), "code %s (see the gateway error list)" % code)


def listing(ledger):
    """Plain text listing for the clerk's screen."""
    lines = ["%-13s %-3s %-10s %-10s %s" % ("id", "knd", "pay date", "status", "response")]
    for e in sorted(ledger.entries(), key=lambda x: (x.pay_day, x.local_id)):
        resp = ""
        if e.response_code:
            resp = "%s %s" % (e.response_code, explain_code(e.response_code))
        lines.append("%-13s %-3s %-10s %-10s %s" % (e.local_id, e.kind, day_text(e.pay_day), e.status, resp))
    return "\n".join(lines)
