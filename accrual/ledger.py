"""Accrual ledgers.

One ledger per employee. An entry is a movement of leave in minutes on a day, tagged with the leave year
it belongs to (identified by the year's first day) and a free reference. Balances are always worked out
from the entries; nothing is stored.

Sign convention: the kinds in ``constants.CREDIT_KINDS`` add to the balance, the others take away, and
the stored ``minutes`` is positive for both. The exception is ``ADJ``, which is stored signed.
"""

from paysuite.accrual import constants as K
from paysuite.accrual import util
from paysuite.core import dates


class LedgerError(Exception):
    pass


class LedgerEntry(object):
    __slots__ = ("seq", "day", "kind", "minutes", "year_start", "ref", "note")

    def __init__(self, seq, day, kind, minutes, year_start, ref="", note=""):
        self.seq = seq
        self.day = day
        self.kind = kind
        self.minutes = minutes
        self.year_start = year_start
        self.ref = ref
        self.note = note

    @property
    def signed(self):
        if self.kind == K.K_ADJUST:
            return self.minutes
        if self.kind in K.CREDIT_KINDS:
            return self.minutes
        return -self.minutes

    def sort_key(self):
        return (self.day, self.seq)

    def line(self):
        """The entry as one text line for the ledger file."""
        return "|".join([str(self.seq), dates.day_text(self.day), self.kind, str(self.minutes),
                         dates.day_text(self.year_start), self.ref.replace("|", "/"),
                         self.note.replace("|", "/")])

    def __repr__(self):
        return "LedgerEntry(%d %s %s %+d)" % (self.seq, dates.day_text(self.day), self.kind, self.signed)


class Ledger(object):
    """The entries of one employee."""

    def __init__(self, staff):
        self.staff = staff
        self._entries = []
        self._next = 1
        self._refs = {}

    # -- posting ---------------------------------------------------------------------------------------
    def post(self, day, kind, minutes, year_start, ref="", note=""):
        if kind not in K.KIND_NAMES:
            raise LedgerError("unknown kind %r" % (kind,))
        if kind != K.K_ADJUST and minutes < 0:
            raise LedgerError("%s cannot be negative" % kind)
        if minutes == 0 and kind != K.K_ADJUST:
            return None
        if ref and (kind, ref) in self._refs:
            raise LedgerError("%s: reference %s already posted" % (self.staff, ref))
        entry = LedgerEntry(self._next, day, kind, minutes, year_start, ref, note)
        self._next += 1
        self._entries.append(entry)
        if ref:
            self._refs[(kind, ref)] = entry
        return entry

    def reverse(self, entry, day, why="reversal"):
        """Post the opposite of ``entry`` on ``day``. Reversing an adjustment posts the negative."""
        if entry.kind == K.K_ADJUST:
            return self.post(day, K.K_ADJUST, -entry.minutes, entry.year_start, "REV%d" % entry.seq, why)
        opposite = _OPPOSITE[entry.kind]
        return self.post(day, opposite, entry.minutes, entry.year_start, "REV%d" % entry.seq, why)

    def has_ref(self, kind, ref):
        return (kind, ref) in self._refs

    # -- reading ----------------------------------------------------------------------------------------
    def entries(self, kind=None, year_start=None, upto=None, since=None):
        for entry in sorted(self._entries, key=LedgerEntry.sort_key):
            if kind is not None and entry.kind != kind:
                continue
            if year_start is not None and entry.year_start != year_start:
                continue
            if upto is not None and entry.day > upto:
                continue
            if since is not None and entry.day < since:
                continue
            yield entry

    def balance(self, upto=None, year_start=None):
        return sum(e.signed for e in self.entries(year_start=year_start, upto=upto))

    def running(self, year_start=None):
        """Yield (entry, balance after it) in date order."""
        total = 0
        for entry in self.entries(year_start=year_start):
            total += entry.signed
            yield entry, total

    def year_starts(self):
        return sorted(set(e.year_start for e in self._entries))

    def by_year(self, upto=None):
        """{year_start: {kind: minutes}} of the stored amounts, adjustments netted into ADJ."""
        out = {}
        for entry in self.entries(upto=upto):
            row = out.setdefault(entry.year_start, {})
            row[entry.kind] = row.get(entry.kind, 0) + entry.minutes
        return out

    def total_of(self, kind, year_start=None):
        return sum(e.minutes for e in self.entries(kind=kind, year_start=year_start))

    def taken_days(self, year_start):
        """Distinct days with leave taken in a year (a day taken in two blocks counts once)."""
        return len(set(e.day for e in self.entries(kind=K.K_TAKEN, year_start=year_start)))

    def last_day(self):
        return max((e.day for e in self._entries), default=None)

    def __len__(self):
        return len(self._entries)


_OPPOSITE = {
    K.K_ACCRUE: K.K_EXPIRE,
    K.K_TAKEN: K.K_BOUGHT,
    K.K_CARRY_OUT: K.K_CARRY_IN,
    K.K_CARRY_IN: K.K_CARRY_OUT,
    K.K_EXPIRE: K.K_ACCRUE,
    K.K_PAYOUT: K.K_ACCRUE,
    K.K_BOUGHT: K.K_TAKEN,
}


class LedgerBook(object):
    """Ledgers for everyone."""

    def __init__(self):
        self._ledgers = {}

    def ledger(self, staff):
        led = self._ledgers.get(staff)
        if led is None:
            led = self._ledgers[staff] = Ledger(staff)
        return led

    def has(self, staff):
        return staff in self._ledgers

    def staff(self):
        return sorted(self._ledgers, key=lambda s: int(s[1:]))

    def ledgers(self):
        for staff in self.staff():
            yield self._ledgers[staff]

    def balances(self, upto=None):
        for led in self.ledgers():
            yield led.staff, led.balance(upto)

    def total_balance(self, upto=None):
        return sum(bal for _staff, bal in self.balances(upto))

    # -- bulk posting ---------------------------------------------------------------------------------
    def post_accruals(self, results, day, ref_prefix="A"):
        """Post AccrualResults (from ``methods.accrue_period``) as ACC entries dated ``day``.

        The reference is made of the prefix, the year and the period's last day, so posting the same
        period twice is refused rather than doubled. Returns the number of entries posted.
        """
        posted = 0
        for res in results:
            ref = "%s%s:%s" % (ref_prefix, util.day_label(res.year.start), util.day_label(res.last))
            led = self.ledger(res.staff)
            if led.has_ref(K.K_ACCRUE, ref):
                continue
            if led.post(day, K.K_ACCRUE, res.minutes, res.year.start, ref, " ".join(res.notes)):
                posted += 1
        return posted

    def post_taken(self, staff, taken, year_start, ref_prefix="T"):
        """Post LeaveTaken blocks (from ``reference``) as TKN entries."""
        led = self.ledger(staff)
        count = 0
        for item in taken:
            ref = "%s%s" % (ref_prefix, util.day_label(item.day))
            if led.has_ref(K.K_TAKEN, ref):
                continue
            led.post(item.day, K.K_TAKEN, item.minutes, year_start, ref, item.note)
            count += 1
        return count

    # -- text form -------------------------------------------------------------------------------------
    def dump_lines(self):
        for led in self.ledgers():
            for entry in led.entries():
                yield "%s|%s" % (led.staff, entry.line())

    def load_lines(self, lines):
        """Read lines written by ``dump_lines``. Bad lines are collected, not raised: returns the list
        of (line number, text) that could not be read."""
        bad = []
        for number, text in enumerate(lines, 1):
            text = text.rstrip("\n")
            if not text or text.startswith("#"):
                continue
            parts = text.split("|")
            if len(parts) != 8:
                bad.append((number, text))
                continue
            try:
                staff = parts[0]
                day = util.day_from_text(parts[2])
                year_start = util.day_from_text(parts[5])
                minutes = int(parts[4])
                led = self.ledger(staff)
                led.post(day, parts[3], minutes, year_start, parts[6], parts[7])
            except (ValueError, LedgerError):
                bad.append((number, text))
        return bad


# --- checks ---------------------------------------------------------------------------------------------------

def verify(book, today=None):
    """Yield (staff, message) for anything odd in the ledgers."""
    for led in book.ledgers():
        run = 0
        previous = None
        for entry in led.entries():
            run += entry.signed
            if previous is not None and entry.day < previous:
                yield led.staff, "entries out of order at seq %d" % entry.seq
            previous = entry.day
            if today is not None and entry.day > today:
                yield led.staff, "entry %d dated in the future" % entry.seq
        for year_start in led.year_starts():
            if led.balance(year_start=year_start) < -K.DEFAULT_DAY_MINUTES * K.STATUTORY_CAP_DAYS:
                yield led.staff, "year %s overdrawn by more than a year's leave" % util.day_label(year_start)
        if run < 0:
            yield led.staff, "overdrawn by %s" % util.hm(-run)


def snapshot(book, upto=None):
    """{staff: balance}, for comparing two points in time."""
    return dict(book.balances(upto))


def diff_snapshots(before, after):
    """Yield (staff, before, after) for each person whose balance changed (missing counts as 0)."""
    for staff in sorted(set(before) | set(after), key=lambda s: int(s[1:])):
        b = before.get(staff, 0)
        a = after.get(staff, 0)
        if a != b:
            yield staff, b, a


# --- later additions ---------------------------------------------------------------------------------------------

def merge_books(target, other):
    """Copy the entries of ``other`` into ``target``, skipping any whose (kind, ref) is already there.

    Used when a late ledger file arrives from the Glasgow office. Entries with no reference cannot be
    told apart, so they are copied only when ``target`` has no ledger for that person. Returns the
    number of entries added."""
    added = 0
    for led in other.ledgers():
        fresh = not target.has(led.staff)
        mine = target.ledger(led.staff)
        for entry in led.entries():
            if entry.ref and mine.has_ref(entry.kind, entry.ref):
                continue
            if not entry.ref and not fresh:
                continue
            mine.post(entry.day, entry.kind, entry.minutes, entry.year_start, entry.ref, entry.note)
            added += 1
    return added


def ageing(ledger, as_of):
    """Unused leave by the year it was earned in: [(year_start, balance)] for years with a balance, oldest
    first. Leave more than two years old is a worry for the auditors."""
    out = []
    for year_start in ledger.year_starts():
        bal = ledger.balance(upto=as_of, year_start=year_start)
        if bal:
            out.append((year_start, bal))
    return out


def oldest_unused(book, as_of):
    """Yield (staff, year_start, balance) for the oldest year with a positive balance, for each person."""
    for led in book.ledgers():
        for year_start, bal in ageing(led, as_of):
            if bal > 0:
                yield led.staff, year_start, bal
                break


def compact(ledger, before_day):
    """Replace all entries dated before ``before_day`` by one ADJ entry per leave year holding the net.

    The history is lost, so this is only used on ledgers being archived. Returns the number of entries
    that were removed."""
    old = [e for e in ledger._entries if e.day < before_day]
    if not old:
        return 0
    net = {}
    for entry in old:
        net[entry.year_start] = net.get(entry.year_start, 0) + entry.signed
    keep = [e for e in ledger._entries if e.day >= before_day]
    ledger._entries = keep
    ledger._refs = dict(((e.kind, e.ref), e) for e in keep if e.ref)
    for year_start in sorted(net):
        if net[year_start]:
            ledger.post(before_day - 1, K.K_ADJUST, net[year_start], year_start, "CMP%d" % year_start,
                        "archived")
    return len(old)


def taken_between(ledger, first_day, last_day):
    return sum(e.minutes for e in ledger.entries(kind=K.K_TAKEN, since=first_day, upto=last_day))


def busiest_days(book, first_day, last_day, top=5):
    """The days with most leave taken across everybody, as [(day, minutes)], biggest first."""
    per_day = {}
    for led in book.ledgers():
        for entry in led.entries(kind=K.K_TAKEN, since=first_day, upto=last_day):
            per_day[entry.day] = per_day.get(entry.day, 0) + entry.minutes
    ranked = sorted(per_day.items(), key=lambda item: (-item[1], item[0]))
    return ranked[:top]
