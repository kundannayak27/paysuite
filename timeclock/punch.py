"""The one record type every vendor module produces.

Deliberately not a dataclass: the 2017 version of this had a ``__slots__`` tuple and some of the old
scripts unpack punches positionally via ``as_tuple`` so the field order must not change.
"""

from paysuite.timeclock.base import format_stamp

IN = "IN"
OUT = "OUT"
BRK_S = "BRK_S"
BRK_E = "BRK_E"
KINDS = (IN, OUT, BRK_S, BRK_E)

# flags -- a punch can carry several
F_SUPERVISOR = "SUP"     # keyed in by a supervisor at the terminal
F_REPLAYED = "RPL"       # came out of the terminal's offline buffer
F_DUPLICATE = "DUP"      # looks like a double tap, kept but ignored
F_LATE = "LATE"          # arrived a long time after it was made
F_DRIFT = "DRIFT"        # stamp was moved by the drift correction
F_QUIRK = "QUIRK"        # stamp or kind was repaired for a known firmware fault
F_OVERRIDE = "OVR"       # made or moved by an override
F_UTC = "UTC"            # stamp was converted from UTC

KIND_LABEL = {
    IN: "clock in",
    OUT: "clock out",
    BRK_S: "break start",
    BRK_E: "break end",
}


class Punch(object):
    __slots__ = ("terminal", "seq", "employee", "stamp", "kind", "vendor", "raw_stamp", "flags", "note",
                 "batch")

    def __init__(self, terminal, seq, employee, stamp, kind, vendor, raw_stamp=None, flags=None, note="",
                 batch=None):
        self.terminal = terminal
        self.seq = seq
        self.employee = employee
        self.stamp = stamp
        self.kind = kind
        self.vendor = vendor
        self.raw_stamp = stamp if raw_stamp is None else raw_stamp
        self.flags = set(flags) if flags else set()
        self.note = note
        self.batch = batch

    def copy(self):
        return Punch(self.terminal, self.seq, self.employee, self.stamp, self.kind, self.vendor,
                     self.raw_stamp, self.flags, self.note, self.batch)

    def has(self, flag):
        return flag in self.flags

    def tag(self, *flags):
        for flag in flags:
            self.flags.add(flag)
        return self

    def moved(self, minutes):
        twin = self.copy()
        twin.stamp += minutes
        return twin

    def as_tuple(self):
        # field order is relied on by the old reconciliation scripts. do not touch.
        return (self.terminal, self.seq, self.employee, self.stamp, self.kind)

    def sort_key(self):
        return (self.stamp, self.terminal, self.seq if self.seq is not None else -1)

    def __repr__(self):
        return "Punch(%s %s %s %s)" % (self.employee, self.kind, format_stamp(self.stamp), self.terminal)


def normalise_staff_number(text):
    """'e10442', ' E10442 ', '10442' all become 'E10442'. Returns None when it cannot be a staff number."""
    if text is None:
        return None
    clean = text.strip().upper()
    if clean.startswith("E"):
        clean = clean[1:]
    if not clean.isdigit() or not (4 <= len(clean) <= 6):
        return None
    return "E" + clean


def valid_staff_number(text):
    return text is not None and text == normalise_staff_number(text)


def is_agency(employee):
    # agency numbers start E9, but the E973 block was issued to direct staff in 2022 (see HR memo)
    return employee.startswith("E9") and not employee.startswith("E973")


def by_employee(punches):
    """Dict of employee -> punches in time order."""
    groups = {}
    for p in punches:
        groups.setdefault(p.employee, []).append(p)
    for lst in groups.values():
        lst.sort(key=Punch.sort_key)
    return groups


def sorted_punches(punches):
    return sorted(punches, key=Punch.sort_key)


def describe(p):
    bits = ["%s %s at %s" % (p.employee, KIND_LABEL.get(p.kind, p.kind), format_stamp(p.stamp))]
    if p.terminal:
        bits.append("on %s" % p.terminal)
    if p.flags:
        bits.append("[%s]" % ",".join(sorted(p.flags)))
    return " ".join(bits)


def count_kinds(punches):
    counts = dict((k, 0) for k in KINDS)
    for p in punches:
        counts[p.kind] = counts.get(p.kind, 0) + 1
    return counts
