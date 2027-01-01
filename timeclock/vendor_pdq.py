"""PDQ Time terminals: ``KEY=value;KEY=value`` event logs.

The 2021 rewrite. Parsing is driven by the tables at the top: add a field to ``FIELDS`` or an event name
to ``EVENTS`` and it works, no code to touch. Sections start with a bracketed header::

    [PDQ id=PDQ-3 fw=4.2.0 tz=local]
    EMP=E10442;TS=20241104T061200;EV=IN;SEQ=88;BATT=81
    TS=20241104T055700;REF=20241104T060000;EV=SYNC

``TS`` is ``YYYYMMDDTHHMMSS`` optionally followed by ``Z`` or an offset. With no suffix it is the
terminal's own wall clock.
"""

import re

from paysuite.timeclock import registry
from paysuite.timeclock.replay import SyncPoint
from paysuite.timeclock.base import VendorFormatError
from paysuite.timeclock.punch import BRK_E, BRK_S, IN, OUT, F_QUIRK, F_SUPERVISOR, F_UTC, Punch
from paysuite.timeclock.punch import normalise_staff_number
from paysuite.timeclock.base import make_stamp, parse_offset, utc_to_uk

TS_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(Z|[+-]\d{2}:?\d{2})?$")
SECTION_RE = re.compile(r"^\[PDQ\s+(.*)\]$")

CLASS_PUNCH = "punch"
CLASS_SYNC = "sync"
CLASS_BOOT = "boot"
CLASS_NOISE = "noise"

# event name -> (class, punch kind)
EVENTS = {
    "IN": (CLASS_PUNCH, IN),
    "CLK_IN": (CLASS_PUNCH, IN),
    "START": (CLASS_PUNCH, IN),
    "OUT": (CLASS_PUNCH, OUT),
    "CLK_OUT": (CLASS_PUNCH, OUT),
    "END": (CLASS_PUNCH, OUT),
    "BS": (CLASS_PUNCH, BRK_S),
    "BRK": (CLASS_PUNCH, BRK_S),
    "BE": (CLASS_PUNCH, BRK_E),
    "BRK_END": (CLASS_PUNCH, BRK_E),
    "SYNC": (CLASS_SYNC, None),
    "BOOT": (CLASS_BOOT, None),
    "PWR": (CLASS_BOOT, None),
    "PING": (CLASS_NOISE, None),
    "DOOR": (CLASS_NOISE, None),
}


def _conv_text(value, ctx):
    return value.strip()


def _conv_int(value, ctx):
    if not value.strip().lstrip("-").isdigit():
        raise ValueError("not a number: %r" % value)
    return int(value)


def _conv_emp(value, ctx):
    emp = normalise_staff_number(value)
    if emp is None:
        raise ValueError("not a staff number: %r" % value)
    return emp


def _conv_event(value, ctx):
    name = value.strip().upper()
    if name not in EVENTS:
        raise ValueError("unknown event %r" % value)
    return name


def _conv_ts(value, ctx):
    """(stamp, seconds, is_utc). Offsets are converted to UTC then to UK wall time."""
    m = TS_RE.match(value.strip())
    if not m:
        raise ValueError("bad timestamp %r" % value)
    y, mo, d, h, mi, s = [int(g) for g in m.groups()[:6]]
    try:
        stamp = make_stamp(y, mo, d, h, mi)
    except ValueError:
        raise ValueError("bad timestamp %r" % value)
    if h > 23 or mi > 59 or s > 59:
        raise ValueError("bad timestamp %r" % value)
    suffix = m.group(7)
    if suffix is None:
        return stamp, s, False
    off = parse_offset(suffix)
    return utc_to_uk(stamp - off), s, True


# key -> (attribute, converter, required for punches)
FIELDS = {
    "EMP": ("employee", _conv_emp, True),
    "TS": ("ts", _conv_ts, True),
    "EV": ("event", _conv_event, True),
    "SEQ": ("seq", _conv_int, False),
    "BATT": ("battery", _conv_int, False),
    "OVR": ("override_by", _conv_emp, False),
    "NOTE": ("note", _conv_text, False),
    "REF": ("ref", _conv_ts, False),
}


class PdqLine(object):
    """Parsed key/value line before it turns into anything."""

    def __init__(self):
        self.employee = None
        self.ts = None
        self.event = None
        self.seq = None
        self.battery = None
        self.override_by = None
        self.note = ""
        self.ref = None


def parse_pairs(line, ctx=None):
    """PdqLine from one line, using the FIELDS table. Raises ValueError with a readable reason."""
    out = PdqLine()
    for chunk in line.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            raise ValueError("no '=' in %r" % chunk)
        key, value = chunk.split("=", 1)
        key = key.strip().upper()
        spec = FIELDS.get(key)
        if spec is None:
            continue    # newer firmware adds keys; ignore the ones we do not know
        attr, conv, _req = spec
        setattr(out, attr, conv(value, ctx))
    return out


def _punch_from(line, term, quirks, section_tz):
    for key, (attr, _conv, required) in FIELDS.items():
        if required and getattr(line, attr) is None:
            raise ValueError("missing %s" % key)
    stamp, secs, was_utc = line.ts
    kind = EVENTS[line.event][1]
    fixed = registry.fix_stamp(stamp, quirks, seconds=secs)
    kind2 = registry.fix_kind(kind, quirks)
    p = Punch(term, line.seq, line.employee, fixed, kind2, "PDQ", raw_stamp=stamp)
    if was_utc:
        p.tag(F_UTC)
    if fixed != stamp or kind2 != kind:
        p.tag(F_QUIRK)
    if line.override_by:
        p.tag(F_SUPERVISOR)
        p.note = "by %s" % line.override_by
    elif line.note:
        p.note = line.note
    return p


def _sync_from(line, term):
    if line.ts is None or line.ref is None:
        raise ValueError("sync needs TS and REF")
    return SyncPoint(term, line.ts[0], line.ref[0])


def parse_section_header(text):
    m = SECTION_RE.match(text.strip())
    if not m:
        raise VendorFormatError("not a PDQ section header: %r" % text)
    info = {}
    for tok in m.group(1).split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            info[k] = v
    return info


def parse_log(text, quirks_lookup=None):
    """Parse a PDQ log (any number of sections). Returns a dict like the Tallyclock parser's."""
    lookup = quirks_lookup or (lambda ident: registry.NO_QUIRKS)
    result = {"sections": [], "punches": [], "syncs": [], "boots": [], "battery": [], "errors": []}
    term = None
    quirks = registry.NO_QUIRKS
    tz = "local"
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("["):
            info = parse_section_header(line)
            term = info.get("id")
            tz = info.get("tz", "local")
            quirks = lookup(term) if term else registry.NO_QUIRKS
            result["sections"].append(info)
            continue
        if term is None:
            result["errors"].append((number, "data before a section header"))
            continue
        try:
            parsed = parse_pairs(line)
            if parsed.event is None:
                raise ValueError("missing EV")
            klass = EVENTS[parsed.event][0]
            if klass == CLASS_PUNCH:
                result["punches"].append(_punch_from(parsed, term, quirks, tz))
            elif klass == CLASS_SYNC:
                result["syncs"].append(_sync_from(parsed, term))
            elif klass == CLASS_BOOT:
                if parsed.ts is not None:
                    result["boots"].append((term, parsed.ts[0]))
            if parsed.battery is not None:
                result["battery"].append((term, parsed.battery))
        except ValueError as exc:
            result["errors"].append((number, str(exc)))
    return result


def render_line(p):
    """Line for a punch (bench rig)."""
    rev = {}
    for name, (klass, kind) in EVENTS.items():
        if klass == CLASS_PUNCH and kind not in rev:
            rev[kind] = name
    from paysuite.timeclock.base import split_stamp
    from paysuite.core.dates import day_text
    day, hh, mm = split_stamp(p.raw_stamp)
    return "EMP=%s;TS=%sT%02d%02d00;EV=%s;SEQ=%d" % (p.employee, day_text(day).replace("-", ""), hh, mm,
                                                     rev[p.kind], p.seq or 0)
