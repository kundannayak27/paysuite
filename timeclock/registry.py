"""Terminal registry and firmware quirks.

Which terminal is where, what it is and what firmware it runs. The table of terminals is typed in by hand
whenever facilities tell us something moved; there is no feed. Terminal ids changed twice (2018 when
Tallyclock arrived, 2022 when the Heathrow fit-out renumbered everything), so old ids are kept in ALIASES.

Firmware faults are kept in one table (``QUIRK_TABLE``) so the vendor modules do not each grow their own
special cases. When the engineers find a new fault in a firmware release it goes in with the model pattern
and the version range it applies to (inclusive); ``quirks_for`` then hands every vendor module the same set
of flags.
"""

import fnmatch
import re

from paysuite.tables import sites
from paysuite.timeclock.base import UnknownTerminal, is_summer


# ---- firmware quirks -------------------------------------------------------


Q_DAY_OFF_BY_ONE = "day_off_by_one"     # day counter starts a day late
Q_NO_DST = "no_dst"                      # clock stays on GMT all year
Q_SEQ_12BIT = "seq_12bit"                # sequence number wraps at 4096
Q_DOUBLE_SEND = "double_send"            # every punch sent twice when the link is slow
Q_BREAK_SWAPPED = "break_swapped"        # break start / break end keys wired the wrong way round
Q_UTC_CLOCK = "utc_clock"                # stamps are UTC, not wall time
Q_EARLY_SECONDS = "early_seconds"        # minute is one ahead when seconds >= 30 (rounds instead of cutting)

NO_QUIRKS = frozenset()

# (model pattern, first version, last version, quirk, who found it / why)
QUIRK_TABLE = [
    ("KT-400", (1, 0, 0), (2, 2, 9), Q_DAY_OFF_BY_ONE, "RM 2016: fixed in 2.3.0"),
    ("KT-400", (1, 0, 0), (2, 6, 0), Q_SEQ_12BIT, "only the early boards, they have a 12 bit counter"),
    ("KT-4*", (2, 4, 0), (2, 4, 3), Q_BREAK_SWAPPED, "Trafford Park noticed lunches starting at 14:00"),
    ("TLY-*", (1, 0, 0), (1, 8, 9), Q_NO_DST, "clock chip has no calendar rules"),
    ("TLY-2", (1, 9, 0), (1, 9, 2), Q_DOUBLE_SEND, "serial retry bug, vendor ticket 4471"),
    ("PDQ-*", (3, 0, 0), (3, 9, 9), Q_EARLY_SECONDS, "v3 firmware rounds the minute"),
    ("PDQ-3?", (4, 0, 0), (4, 1, 7), Q_DOUBLE_SEND, "wifi reconnect resends the last batch"),
    ("CW-*", (0, 0, 0), (99, 0, 0), Q_UTC_CLOCK, "cloud units always report UTC"),
]

# the old spellings used by the 2019 import tool; the rota team still has scripts that use them
OLD_NAMES = {
    "DAYSHIFT": Q_DAY_OFF_BY_ONE,
    "NODST": Q_NO_DST,
    "SEQ12": Q_SEQ_12BIT,
}


def parse_version(text):
    """Version tuple from strings like '2.4.1', 'v2.04', 'FW 4.1.7-rc2'. Missing parts are zero."""
    nums = [int(n) for n in re.findall(r"\d+", text or "")]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def version_text(version):
    return ".".join(str(n) for n in version)


def quirks_for(model, version_str):
    """Set of quirk names for a terminal model and firmware version string."""
    ver = parse_version(version_str)
    found = set()
    for pattern, lo, hi, quirk, _why in QUIRK_TABLE:
        if fnmatch.fnmatchcase(model, pattern) and lo <= ver <= hi:
            found.add(quirk)
    return frozenset(found)


def why(quirk):
    for _pattern, _lo, _hi, name, note in QUIRK_TABLE:
        if name == quirk:
            return note
    return "unknown quirk"


def translate_old(names):
    """Turn old quirk spellings into current ones, leaving anything else alone."""
    return frozenset(OLD_NAMES.get(n, n) for n in names)


def seq_modulus(quirks, default):
    """Where the terminal's sequence counter wraps to zero."""
    if Q_SEQ_12BIT in quirks:
        return 4096
    return default


def fix_stamp(stamp, quirks, seconds=None):
    """Undo whatever the firmware did to a wall-clock minute stamp.

    ``stamp`` is what the terminal said. UTC handling is not done here because only the vendor module
    knows which of its fields are UTC; this covers the faults that leave the stamp looking like wall time.
    """
    out = stamp
    if Q_DAY_OFF_BY_ONE in quirks:
        out += 1440
    if Q_NO_DST in quirks and is_summer(out + 60):
        # recorded in GMT; wall clock was an hour ahead
        out += 60
    if Q_EARLY_SECONDS in quirks and seconds is not None and seconds >= 30:
        out -= 1
    return out


def fix_kind(kind, quirks):
    if Q_BREAK_SWAPPED in quirks:
        if kind == "BRK_S":
            return "BRK_E"
        if kind == "BRK_E":
            return "BRK_S"
    return kind


# ---- terminal registry -----------------------------------------------------


VENDOR_KRONOR = "KRN"
VENDOR_TALLY = "TLY"
VENDOR_PDQ = "PDQ"
VENDOR_CHRONO = "CHR"

VENDOR_NAMES = {
    VENDOR_KRONOR: "Kronor Systems",
    VENDOR_TALLY: "Tallyclock",
    VENDOR_PDQ: "PDQ Time",
    VENDOR_CHRONO: "ChronoWeb",
}

# id, vendor, model, firmware, site, location, installed, retired
ROWS = [
    ("K101", "KRN", "KT-400", "2.1.0", "MAN1", "Inbound gate", "2015-03-02", None),
    ("K102", "KRN", "KT-400", "2.2.4", "MAN1", "Despatch door 2", "2015-03-02", None),
    ("K103", "KRN", "KT-400", "2.3.1", "MAN2", "Main entrance", "2016-01-18", None),
    ("K201", "KRN", "KT-450", "2.4.2", "BHM2", "Canteen lobby", "2016-09-05", None),
    ("K202", "KRN", "KT-450", "2.5.0", "BHM2", "Dock office", "2016-09-05", None),
    ("K301", "KRN", "KT-450", "2.6.1", "LDS1", "Gatehouse", "2017-06-12", "2024-02-29"),
    ("T01", "TLY", "TLY-1", "1.8.2", "LDS1", "Gatehouse", "2018-02-26", None),
    ("T02", "TLY", "TLY-1", "1.8.9", "GLA1", "Reception", "2018-03-12", None),
    ("T05", "TLY", "TLY-2", "1.9.2", "BRS3", "Goods in", "2018-10-01", None),
    ("T07", "TLY", "TLY-2", "1.9.2", "NCL1", "Warehouse annexe", "2019-02-04", None),
    ("T08", "TLY", "TLY-2", "2.0.1", "NCL1", "Yard cabin", "2019-02-04", None),
    ("T09", "TLY", "TLY-2", "2.0.1", "MAN2", "Dock 14", "2019-07-22", None),
    ("PDQ-1", "PDQ", "PDQ-30", "3.2.0", "LON1", "Staff entrance", "2021-04-19", None),
    ("PDQ-2", "PDQ", "PDQ-30", "3.4.1", "LON1", "Cold store lobby", "2021-04-19", None),
    ("PDQ-3", "PDQ", "PDQ-35", "4.1.2", "LON2", "Main gate", "2022-01-10", None),
    ("PDQ-4", "PDQ", "PDQ-35", "4.2.0", "LON2", "Packing hall", "2022-01-10", None),
    ("PDQ-5", "PDQ", "PDQ-35", "4.2.0", "LHR", "Cargo gate A", "2022-11-28", None),
    ("CW-LHR-B", "CHR", "CW-X1", "6.0.3", "LHR", "Cargo gate B", "2023-05-15", None),
    ("CW-LHR-C", "CHR", "CW-X1", "6.0.3", "LHR", "Airside office", "2023-05-15", None),
    ("CW-MAN1-A", "CHR", "CW-X2", "6.2.0", "MAN1", "Inbound gate", "2024-02-26", None),
    ("CW-BHM2-A", "CHR", "CW-X2", "6.2.0", "BHM2", "Canteen lobby", "2024-03-04", None),
    ("CW-LDS1-A", "CHR", "CW-X2", "6.2.1", "LDS1", "Gatehouse", "2024-02-29", None),
]

# old id -> current id
ALIASES = {
    "KT1": "K101",
    "KT2": "K102",
    "LHR-1": "PDQ-5",
    "LHR1": "PDQ-5",
    "TC07": "T07",
    "TC08": "T08",
}


class Terminal(object):
    __slots__ = ("ident", "vendor", "model", "firmware", "site", "location", "installed", "retired")

    def __init__(self, ident, vendor, model, fw, site, location, installed, retired=None):
        self.ident = ident
        self.vendor = vendor
        self.model = model
        self.firmware = fw
        self.site = site
        self.location = location
        self.installed = installed
        self.retired = retired

    @property
    def quirks(self):
        return quirks_for(self.model, self.firmware)

    def active_on(self, day_iso):
        """True when the terminal was in service on an ISO date text."""
        if day_iso < self.installed:
            return False
        if self.retired is not None and day_iso > self.retired:
            return False
        return True

    def label(self):
        return "%s (%s, %s)" % (self.ident, sites.site_name(self.site), self.location)

    def __repr__(self):
        return "Terminal(%s)" % self.ident


class Registry(object):
    def __init__(self, rows=None, aliases=None):
        self._by_id = {}
        self._aliases = dict(ALIASES if aliases is None else aliases)
        for row in (ROWS if rows is None else rows):
            term = Terminal(*row)
            self._by_id[term.ident] = term

    def resolve(self, ident):
        """Current id for an id or old alias, or None."""
        if ident in self._by_id:
            return ident
        ident2 = self._aliases.get(ident)
        if ident2 in self._by_id:
            return ident2
        # some dumps carry the id in lower case or padded
        probe = ident.strip().upper()
        if probe in self._by_id:
            return probe
        return self._aliases.get(probe)

    def get(self, ident):
        cur = self.resolve(ident)
        if cur is None:
            raise UnknownTerminal("terminal not in registry: %r" % ident, terminal=ident)
        return self._by_id[cur]

    def known(self, ident):
        return self.resolve(ident) is not None

    def site_of(self, ident, default=None):
        cur = self.resolve(ident)
        if cur is None:
            return default
        return self._by_id[cur].site

    def quirks_of(self, ident):
        cur = self.resolve(ident)
        if cur is None:
            return NO_QUIRKS
        return self._by_id[cur].quirks

    def all(self):
        return [self._by_id[k] for k in sorted(self._by_id)]

    def for_site(self, site):
        return [t for t in self.all() if t.site == site]

    def for_vendor(self, vendor):
        return [t for t in self.all() if t.vendor == vendor]

    def active_on(self, day_iso):
        return [t for t in self.all() if t.active_on(day_iso)]

    def site_codes(self):
        return sorted(set(t.site for t in self._by_id.values()))

    def add(self, term):
        self._by_id[term.ident] = term


_DEFAULT = None


def default_registry():
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = Registry()
    return _DEFAULT


def audit(reg):
    """Things in the registry that look wrong. Empty list means nothing found."""
    problems = []
    seen = {}
    for term in reg.all():
        if term.vendor not in VENDOR_NAMES:
            problems.append("%s: unknown vendor %r" % (term.ident, term.vendor))
        if term.site not in sites.SITE_NAMES:
            problems.append("%s: site %s is not in Annex B" % (term.ident, term.site))
        if parse_version(term.firmware) == (0, 0, 0):
            problems.append("%s: firmware %r not understood" % (term.ident, term.firmware))
        if term.retired is not None and term.retired < term.installed:
            problems.append("%s: retired before it was installed" % term.ident)
        key = (term.site, term.location)
        if key in seen and term.retired is None and reg.get(seen[key]).retired is None:
            problems.append("%s and %s are in the same place" % (term.ident, seen[key]))
        seen[key] = term.ident
    for old, new in sorted(reg._aliases.items()):
        if new not in reg._by_id:
            problems.append("alias %s points at missing terminal %s" % (old, new))
    return problems


def firmware_summary(reg):
    """Lines of text: one per model/firmware pair with the count of terminals on it."""
    counts = {}
    for term in reg.all():
        if term.retired is None:
            key = (term.model, term.firmware)
            counts[key] = counts.get(key, 0) + 1
    out = []
    for (model, fw), n in sorted(counts.items()):
        flagged = ",".join(sorted(quirks_for(model, fw)))
        out.append("%-8s %-7s x%d  %s" % (model, fw, n, flagged or "-"))
    return out


def load_changes(reg, text):
    """Apply a change file to a registry. Lines (# comments allowed):

        MOVE   T07 NCL1 "Warehouse annexe"
        FW     K102 2.3.1
        RETIRE K301 2024-02-29
        ALIAS  OLD-ID NEW-ID

    Returns the list of lines that could not be applied, as (line number, reason).
    """
    bad = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        bits = line.split(None, 2)
        verb = bits[0].upper()
        try:
            if verb == "ALIAS":
                old, new = bits[1], bits[2].strip()
                if not reg.known(new):
                    raise UnknownTerminal("no terminal %s" % new)
                reg._aliases[old.upper()] = reg.resolve(new)
                continue
            term = reg.get(bits[1])
            arg = bits[2].strip() if len(bits) > 2 else ""
            if verb == "FW":
                term.firmware = arg
            elif verb == "RETIRE":
                term.retired = arg
            elif verb == "MOVE":
                site, _sp, where = arg.partition(" ")
                term.site = site
                term.location = where.strip().strip('"')
            else:
                bad.append((n, "unknown verb %s" % verb))
        except (IndexError, UnknownTerminal) as exc:
            bad.append((n, str(exc) or "missing argument"))
    return bad
