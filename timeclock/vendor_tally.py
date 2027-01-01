"""Tallyclock serial dumps.

Plain functions, no classes -- this was the quick job done in a week in 2018 when the first Tallyclock
units were bolted up at Leeds, and nobody has had the nerve to tidy it. A dump is text, one record per
line, fields split on ``|``::

    #TLY1 T07 fw=1.9.2 dump=2024-11-05T07:00
    TLY|T07|000123|E10442|241104|0612|I|5F
    #SYNC|T07|241104|0300|241104|0302
    #BOOT|T07|241103|2210
    #BATT|T07|3.61

Punch lines end in a checksum: the XOR of every character before the final ``|``, two hex digits.
Direction is I, O, B (break start), R (break end, "resume") or X, which cancels the same employee's
latest punch on that terminal.
"""

from paysuite.timeclock import registry
from paysuite.timeclock.replay import SyncPoint
from paysuite.timeclock.punch import BRK_E, BRK_S, IN, OUT, F_QUIRK, Punch, normalise_staff_number
from paysuite.timeclock.base import make_stamp

DIRECTIONS = {"I": IN, "O": OUT, "B": BRK_S, "R": BRK_E}
VOID = "X"

SEQ_MODULUS = 1000000

# set by the last parse, read by the (old) ops report -- yes, a global. see health.py before changing.
last_error_count = 0


def checksum(text):
    """XOR of all characters, two upper-case hex digits."""
    acc = 0
    for ch in text:
        acc ^= ord(ch)
    return "%02X" % acc


def split_line(line):
    """Fields of a record line, or None for blank lines."""
    line = line.strip()
    if not line:
        return None
    return line.split("|")


def with_checksum(body):
    # used by the bench rig to build lines
    return "%s|%s" % (body, checksum(body))


def check_line(line):
    """True when the trailing checksum is right."""
    line = line.strip()
    cut = line.rfind("|")
    if cut < 0:
        return False
    return checksum(line[:cut]) == line[cut + 1:].upper()


def _stamp6(day6, time4):
    """Stamp for 'yymmdd' and 'hhmm', or None when they are not a date and time."""
    if len(day6) != 6 or len(time4) != 4:
        return None
    if not (day6.isdigit() and time4.isdigit()):
        return None
    yy, mo, dd = int(day6[:2]), int(day6[2:4]), int(day6[4:])
    hh, mi = int(time4[:2]), int(time4[2:])
    if hh > 23 or mi > 59:
        return None
    try:
        return make_stamp(2000 + yy, mo, dd, hh, mi)
    except ValueError:
        return None


def parse_header(line):
    """(terminal, {key: value}) from the '#TLY1' line."""
    parts = line.split()
    info = {}
    for tok in parts[2:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            info[k] = v
    return parts[1] if len(parts) > 1 else None, info


def parse_punch_fields(fields, quirks):
    """Punch from the split fields of a TLY line, or a string saying why not."""
    if len(fields) != 8:
        return "wrong field count %d" % len(fields)
    _tag, term, seq, emp, day6, time4, direction, _chk = fields
    if not seq.isdigit():
        return "bad sequence %r" % seq
    employee = normalise_staff_number(emp)
    if employee is None:
        return "bad staff number %r" % emp
    stamp = _stamp6(day6, time4)
    if stamp is None:
        return "bad date/time %s %s" % (day6, time4)
    if direction == VOID:
        kind = VOID
    else:
        kind = DIRECTIONS.get(direction)
        if kind is None:
            return "bad direction %r" % direction
    fixed = registry.fix_stamp(stamp, quirks)
    kind2 = kind if kind == VOID else registry.fix_kind(kind, quirks)
    p = Punch(term, int(seq), employee, fixed, kind2, "TLY", raw_stamp=stamp)
    if fixed != stamp or kind2 != kind:
        p.tag(F_QUIRK)
    return p


def parse_sync_fields(fields):
    # #SYNC|term|yymmdd|hhmm|yymmdd|hhmm  -- terminal's idea first, then the reference
    if len(fields) != 6:
        return None
    mine = _stamp6(fields[2], fields[3])
    ref = _stamp6(fields[4], fields[5])
    if mine is None or ref is None:
        return None
    return SyncPoint(fields[1], mine, ref)


def apply_voids(punches):
    """Remove the punch each X line cancels (latest earlier punch of the same employee, same terminal)."""
    kept = []
    voided = []
    for p in punches:
        if p.kind != VOID:
            kept.append(p)
            continue
        target = None
        for idx in range(len(kept) - 1, -1, -1):
            q = kept[idx]
            if q.employee == p.employee and q.terminal == p.terminal:
                target = idx
                break
        if target is None:
            voided.append((p, None))
        else:
            voided.append((p, kept.pop(target)))
    return kept, voided


def parse_dump(text, quirks_lookup=None, strict_checksum=True):
    """Parse a whole dump. Returns a dict with keys

    header, punches, syncs, boots, battery, errors (list of (line number, reason)), voids.
    """
    global last_error_count
    result = {"header": None, "terminal": None, "punches": [], "syncs": [], "boots": [], "battery": [],
              "errors": [], "voids": []}
    lookup = quirks_lookup or (lambda ident: registry.NO_QUIRKS)
    raw_punches = []
    for number, line in enumerate(text.splitlines(), 1):
        fields = split_line(line)
        if fields is None:
            continue
        head = fields[0]
        if head.startswith("#TLY"):
            term, info = parse_header(line.strip())
            result["header"] = info
            result["terminal"] = term
            continue
        if head == "TLY":
            if strict_checksum and not check_line(line):
                result["errors"].append((number, "checksum"))
                continue
            quirks = lookup(fields[1]) if len(fields) > 1 else registry.NO_QUIRKS
            got = parse_punch_fields(fields, quirks)
            if isinstance(got, str):
                result["errors"].append((number, got))
            else:
                raw_punches.append(got)
        elif head == "#SYNC":
            sp = parse_sync_fields(fields)
            if sp is None:
                result["errors"].append((number, "bad sync line"))
            else:
                result["syncs"].append(sp)
        elif head == "#BOOT":
            if len(fields) == 4 and _stamp6(fields[2], fields[3]) is not None:
                result["boots"].append((fields[1], _stamp6(fields[2], fields[3])))
            else:
                result["errors"].append((number, "bad boot line"))
        elif head == "#BATT":
            try:
                result["battery"].append((fields[1], float(fields[2])))
            except (IndexError, ValueError):
                result["errors"].append((number, "bad battery line"))
        else:
            # unknown # lines are tolerated, anything else is noise
            if not head.startswith("#"):
                result["errors"].append((number, "unrecognised line"))
    kept, voided = apply_voids(raw_punches)
    result["punches"] = kept
    result["voids"] = voided
    last_error_count = len(result["errors"])
    return result


def low_battery(readings, threshold=3.3):
    """Terminal ids whose latest reading is under the threshold (volts)."""
    latest = {}
    for term, volts in readings:
        latest[term] = volts
    return sorted(t for t, v in latest.items() if v < threshold)


def render_punch(p):
    """Back to a dump line (bench rig)."""
    rev = dict((v, k) for k, v in DIRECTIONS.items())
    day = "%02d%02d%02d" % _ymd(p.raw_stamp)
    hhmm = "%02d%02d" % divmod(p.raw_stamp % 1440, 60)
    body = "TLY|%s|%06d|%s|%s|%s|%s" % (p.terminal, p.seq % SEQ_MODULUS, p.employee, day, hhmm, rev[p.kind])
    return with_checksum(body)


def _ymd(stamp):
    from datetime import date
    d = date.fromordinal(stamp // 1440)
    return d.year % 100, d.month, d.day
