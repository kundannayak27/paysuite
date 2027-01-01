"""Top level: raw terminal files in, timesheet lines and a health report out.

``run`` is the only function most callers need. The sources are ``(name, data)`` pairs; the vendor is
sniffed from the data unless the caller says. Nothing here reads files except ``read_source``.
"""

from paysuite.core.dates import day_text
from paysuite.timeclock import health, pairing, overrides as ovr
from paysuite.timeclock import vendor_chrono, vendor_kronor, vendor_pdq, vendor_tally
from paysuite.timeclock.replay import DriftBook
from paysuite.timeclock.base import FrameError, VendorFormatError
from paysuite.timeclock.export import build_lines
from paysuite.timeclock.registry import (VENDOR_CHRONO, VENDOR_KRONOR, VENDOR_PDQ, VENDOR_TALLY,
                                          default_registry)
from paysuite.timeclock.replay import ReplayBuffer

PERIOD_DAYS = 14


def sniff_vendor(data):
    """Vendor code for the bytes/text of a file, or None."""
    if isinstance(data, str):
        head = data.lstrip()[:16]
        raw_head = head.encode("latin-1", "replace")
    else:
        raw_head = bytes(data[:16]).lstrip()
        head = raw_head.decode("latin-1")
    if raw_head.startswith(vendor_kronor.MAGIC):
        return VENDOR_KRONOR
    if head.startswith("#TLY"):
        return VENDOR_TALLY
    if head.startswith("[PDQ"):
        return VENDOR_PDQ
    if head.startswith("<"):
        return VENDOR_CHRONO
    return None


def read_source(path):
    """(name, bytes) for a file. Explicit call only."""
    with open(path, "rb") as fh:
        return (path, fh.read())


def _as_text(data):
    if isinstance(data, str):
        return data
    return bytes(data).decode("utf-8", "replace")


class RunResult(object):
    def __init__(self):
        self.punches = []
        self.pairs = []
        self.exceptions = []
        self.bounces = []
        self.export = None
        self.override_outcomes = []
        self.notes = []
        self.rejects_by_terminal = {}
        self.syncs = []
        self.boots = []
        self.battery = []
        self.gaps = []
        self.health = {}
        self.replay_stats = None

    def note(self, text):
        self.notes.append(text)

    def summary(self):
        lines = self.export.texts() if self.export is not None else []
        return ("%d punches, %d shifts exported, %d exceptions, %d rejected at export, %d overrides refused"
                % (len(self.punches), len(lines), len(self.exceptions),
                   len(self.export.rejects) if self.export else 0,
                   len([o for o in self.override_outcomes if not o.applied])))


def _count_reject(result, terminal, n=1):
    result.rejects_by_terminal[terminal] = result.rejects_by_terminal.get(terminal, 0) + n


def decode_source(name, data, registry, result, vendor=None):
    """Decode one source into punches; fold everything else it carried into ``result``."""
    kind = vendor or sniff_vendor(data)
    lookup = registry.quirks_of
    if kind is None:
        result.note("%s: format not recognised" % name)
        return []
    try:
        if kind == VENDOR_KRONOR:
            punches = []
            for batch in vendor_kronor.KronorDecoder(lookup).decode_stream(
                    data if not isinstance(data, str) else data.encode("latin-1")):
                punches.extend(batch.punches)
                _count_reject(result, batch.terminal, len(batch.rejects))
                for w in batch.warnings:
                    result.note("%s: %s: %s" % (name, batch.terminal, w))
            return punches
        if kind == VENDOR_TALLY:
            got = vendor_tally.parse_dump(_as_text(data), lookup)
            term = got["terminal"]
        elif kind == VENDOR_PDQ:
            got = vendor_pdq.parse_log(_as_text(data), lookup)
            term = None
        else:
            export = vendor_chrono.parse_export(_as_text(data), lookup)
            for dev in export.devices:
                _count_reject(result, dev.ident, len(dev.errors))
                nums = vendor_chrono.health_numbers(dev)
                if nums["battery"] is not None:
                    result.battery.append((dev.ident, nums["battery"]))
            return export.punches()
    except (FrameError, VendorFormatError) as exc:
        result.note("%s: %s" % (name, exc))
        return []
    result.syncs.extend(got["syncs"])
    result.boots.extend(got["boots"])
    result.battery.extend(got["battery"])
    for _line, _reason in got["errors"]:
        _count_reject(result, term or "?")
    return got["punches"]


def period_bounds(first_day):
    """(first stamp, last stamp exclusive) of a 14 day pay period starting on day ordinal ``first_day``."""
    return first_day * 1440, (first_day + PERIOD_DAYS) * 1440


def run(sources, roster, registry=None, schedule=None, override_text="", supervisors=None, period_start=None,
        now=None, break_policy="auto"):
    """Process terminal files. ``period_start`` (day ordinal) limits the run to one pay period."""
    registry = registry or default_registry()
    result = RunResult()
    buf = ReplayBuffer(registry.quirks_of)
    for idx, (name, data) in enumerate(sources, 1):
        got = decode_source(name, data, registry, result)
        buf.add_batch(got, batch_id=idx)
    result.replay_stats = buf.stats
    result.gaps = buf.gaps()
    punches = buf.drain()

    book = DriftBook()
    book.add_points(result.syncs)
    book.correct_all(punches)
    punches = sorted(punches, key=lambda p: p.sort_key())

    if override_text:
        found, refused = ovr.parse_text(override_text)
        punches, outcomes = ovr.apply_to_punches(punches, found, supervisors)
        result.override_outcomes = refused + outcomes
    else:
        found = []

    if period_start is not None:
        lo, hi = period_bounds(period_start)
        inside = [p for p in punches if lo <= p.stamp < hi]
        if len(inside) != len(punches):
            result.note("%d punches outside %s..: not processed" % (len(punches) - len(inside),
                                                                     day_text(period_start)))
        punches = inside
    result.punches = punches

    machine = pairing.PairingMachine(registry.site_of)
    machine.feed_all(punches)
    pairs = machine.finish()
    for p, text in machine.strays:
        result.note("stray break: %s %s" % (p.employee, text))
    usable, result.exceptions, result.bounces = pairing.resolve_all(pairs, schedule, pairing.TypicalLengths())
    result.override_outcomes += ovr.apply_breaks(usable, found, supervisors)
    result.pairs = usable
    result.export = build_lines(usable, roster, break_policy)

    result.health = health.collect(punches, result.rejects_by_terminal, result.boots, result.battery,
                                   result.gaps, book.worst_by_terminal(), registry)
    return result


def run_files(paths, roster, **kwargs):
    """Like ``run`` but takes file paths. Reads the files; everything else is the same."""
    return run([read_source(p) for p in paths], roster, **kwargs)


def vendor_mix(sources):
    """{vendor code: number of sources} for a list of (name, data), counting unknown as None."""
    out = {}
    for _name, data in sources:
        v = sniff_vendor(data)
        out[v] = out.get(v, 0) + 1
    return out
