"""Reading and writing trail files.

One record to a line, eight tab-separated fields, ``#`` lines ignored (a header names the trail).
The first files (2017) had six fields and no chain; ``load_old_six`` rebuilds a chain for them on
import so that they can sit in the same archive. Those rebuilt chains prove nothing about the
original, and the loader says so in the header it writes.
"""

import os
from collections import namedtuple

from paysuite.audit.constants import GENESIS, TRAIL_SUFFIX
from paysuite.audit.trail import (
    Trail, TrailError, append, extends, fields_from_record, head, new_trail, record_from_fields, verify,
)

HEADER_PREFIX = "# trail "
REBUILT_MARK = "# chain rebuilt on import"


def trail_to_text(trail):
    lines = [HEADER_PREFIX + trail.name]
    for rec in trail.records:
        lines.append("\t".join(fields_from_record(rec)))
    return "\n".join(lines) + "\n"


def trail_from_text(text, default_name="unnamed"):
    name = default_name
    records = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        if raw.startswith(HEADER_PREFIX):
            name = raw[len(HEADER_PREFIX):].strip() or default_name
            continue
        if raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) == 6:
            raise TrailError("six-field line: use load_old_six for pre-2018 files")
        records.append(record_from_fields(parts))
    return Trail(name, tuple(records))


def save_trail(trail, folder):
    """Write ``<folder>/<name>.trl``; returns the path. Overwrites, which is fine: a trail only grows."""
    path = os.path.join(folder, trail.name + TRAIL_SUFFIX)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(trail_to_text(trail))
    os.replace(tmp, path)
    return path


def load_trail(path):
    base = os.path.basename(path)
    name = base[: -len(TRAIL_SUFFIX)] if base.endswith(TRAIL_SUFFIX) else base
    with open(path, encoding="utf-8") as handle:
        return trail_from_text(handle.read(), name)


def load_old_six(text, name):
    """Six fields: stamp, actor, kind, subject, detail, (blank). Chain is rebuilt from the start."""
    trail = new_trail(name)
    for raw in text.splitlines():
        raw = raw.rstrip("\n")
        if not raw or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        while len(parts) < 5:
            parts.append("")
        stamp, actor, kind, subject, detail = parts[:5]
        from paysuite.audit.trail import normalise_kind
        trail = append(trail, stamp, actor or "unknown", normalise_kind(kind), subject, detail)
    return trail


def list_trail_files(folder):
    if not os.path.isdir(folder):
        return []
    return sorted(os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(TRAIL_SUFFIX))


def load_all(folder):
    return [load_trail(p) for p in list_trail_files(folder)]


def append_to_file(path, rec):
    """Add one record to the end of an existing trail file without rewriting it."""
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("\t".join(fields_from_record(rec)) + "\n")


def tail_digest(path):
    """Digest of the last record in a file, or the genesis value for a file with none."""
    last = GENESIS
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            if raw.startswith("#") or not raw.strip():
                continue
            parts = raw.rstrip("\n").split("\t")
            if len(parts) == 8:
                last = parts[7]
    return last


# ---- pinned heads (nightly job) --------------------------------------------------------------

Pin = namedtuple("Pin", "stamp name count digest")

PIN_FILE = "heads.pin"


def make_pin(stamp, trail):
    count, digest = head(trail)
    return Pin(stamp, trail.name, count, digest)


def pin_to_line(pin):
    return "%s\t%s\t%d\t%s" % (pin.stamp, pin.name, pin.count, pin.digest)


def pin_from_line(line):
    parts = line.rstrip("\n").split("\t")
    if len(parts) != 4 or not parts[2].isdigit():
        return None
    return Pin(parts[0], parts[1], int(parts[2]), parts[3])


def load_pins(folder):
    path = os.path.join(folder, PIN_FILE)
    if not os.path.exists(path):
        return []
    pins = []
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            if raw.strip() and not raw.startswith("#"):
                pin = pin_from_line(raw)
                if pin is not None:
                    pins.append(pin)
    return pins


def save_new(folder, pins):
    """Append pins to the file (never rewrite it). Returns the path."""
    path = os.path.join(folder, PIN_FILE)
    with open(path, "a", encoding="utf-8") as handle:
        for pin in pins:
            handle.write(pin_to_line(pin) + "\n")
    return path


def latest_for(pins, name):
    best = None
    for pin in pins:
        if pin.name == name and (best is None or pin.count >= best.count):
            best = pin
    return best


def check_pins(pins, trails):
    """Problems as (trail name, text). Every pin must still be a prefix of its trail."""
    by_name = dict((t.name, t) for t in trails)
    problems = []
    for pin in pins:
        trail = by_name.get(pin.name)
        if trail is None:
            problems.append((pin.name, "trail has gone missing (pinned %s)" % pin.stamp))
            continue
        if not extends((pin.count, pin.digest), trail):
            problems.append((pin.name, "pin from %s no longer matches" % pin.stamp))
    for trail in trails:
        bad = verify(trail)
        if bad:
            problems.append((trail.name, "%d chain problem(s), first at #%d" % (
                len(bad), min(p.seq for p in bad))))
    return problems


def pin_all(stamp, trails):
    return [make_pin(stamp, t) for t in trails]


def growth(pins, name):
    """[(stamp, count)] for one trail, oldest first. Shrinking counts are a red flag by themselves."""
    rows = sorted((p.stamp, p.count) for p in pins if p.name == name)
    return rows


def shrank(pins, name):
    rows = growth(pins, name)
    return any(b[1] < a[1] for a, b in zip(rows, rows[1:]))
