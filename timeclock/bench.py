"""Bench rig: makes terminal files for the engineers' soak tests and for the parsers' self check.

Not used in production runs. ``Shape`` describes one person's working day, ``make_punches`` turns a list
of them into punches, and one ``render_*`` function per vendor writes the punches in that vendor's own
format. The faults you can ask for (``dup``, ``drop_out``, ``skew``) are the ones we have actually seen.
"""

import random
from datetime import date

from paysuite.core.dates import day_text, parse_stamp
from paysuite.timeclock import export, ingest, vendor_chrono, vendor_kronor, vendor_pdq, vendor_tally
from paysuite.timeclock.base import FrameError, format_stamp, split_stamp
from paysuite.timeclock.pairing import PairingMachine, pair_punches
from paysuite.timeclock.punch import BRK_E, BRK_S, IN, OUT, Punch
from paysuite.timeclock.replay import DriftBook, ReplayBuffer, SyncPoint


class Shape(object):
    """One person's shift on one day, in 'YYYY-MM-DD HH:MM' text."""

    def __init__(self, employee, start, end, break_start=None, break_end=None, terminal="K101",
                 drop_out=False, drop_in=False, dup=False, skew=0):
        self.employee = employee
        self.start = start
        self.end = end
        self.break_start = break_start
        self.break_end = break_end
        self.terminal = terminal
        self.drop_out = drop_out
        self.drop_in = drop_in
        self.dup = dup
        self.skew = skew        # minutes the terminal clock is wrong by


def make_punches(shapes, first_seq=1, seed=None):
    """List of Punch for the shapes. Sequence numbers run on per terminal."""
    rng = random.Random(seed) if seed is not None else None
    seqs = {}
    out = []

    def emit(shape, text, kind):
        stamp = parse_stamp(text)
        if stamp is None:
            raise ValueError("bad time %r" % text)
        if rng is not None:
            stamp += rng.choice((-1, 0, 0, 1))
        seq = seqs.get(shape.terminal, first_seq)
        seqs[shape.terminal] = seq + 1
        p = Punch(shape.terminal, seq, shape.employee, stamp + shape.skew, kind, "BENCH")
        out.append(p)
        if shape.dup:
            out.append(Punch(shape.terminal, seq + 1000, shape.employee, stamp + shape.skew + 1, kind,
                             "BENCH"))
            seqs[shape.terminal] = seq + 2

    for shape in shapes:
        if not shape.drop_in:
            emit(shape, shape.start, IN)
        if shape.break_start:
            emit(shape, shape.break_start, BRK_S)
            emit(shape, shape.break_end, BRK_E)
        if not shape.drop_out:
            emit(shape, shape.end, OUT)
    out.sort(key=lambda p: (p.terminal, p.seq))
    return out


def for_terminal(punches, terminal):
    return [p for p in punches if p.terminal == terminal]


# -- Kronor ---------------------------------------------------------------------------------------
def render_kronor(punches, terminal_no, base_year=2000, batch_no=1):
    enc = vendor_kronor.KronorEncoder(terminal_no, base_year, batch_no)
    for p in punches:
        day, hh, mm = split_stamp(p.stamp)
        badge = int(p.employee[1:])
        enc.add(badge, day, hh * 60 + mm, p.kind, p.seq % 65536)
    return enc.build()


# -- Tallyclock -----------------------------------------------------------------------------------
def render_tally(punches, terminal, fw="1.9.2", syncs=(), dump="2024-11-05T07:00"):
    lines = ["#TLY1 %s fw=%s dump=%s" % (terminal, fw, dump)]
    for p in punches:
        lines.append(vendor_tally.render_punch(p))
    for mine, ref in syncs:
        d1, h1, m1 = split_stamp(mine)
        d2, h2, m2 = split_stamp(ref)
        lines.append("#SYNC|%s|%s|%02d%02d|%s|%02d%02d" % (
            terminal, _yymmdd(d1), h1, m1, _yymmdd(d2), h2, m2))
    return "\n".join(lines) + "\n"


def _yymmdd(day):
    return day_text(day).replace("-", "")[2:]


# -- PDQ ------------------------------------------------------------------------------------------
def render_pdq(punches, terminal, fw="4.2.0"):
    lines = ["[PDQ id=%s fw=%s tz=local]" % (terminal, fw)]
    for p in punches:
        lines.append(vendor_pdq.render_line(p))
    return "\n".join(lines) + "\n"


# -- ChronoWeb ------------------------------------------------------------------------------------
def render_chrono(punches_by_device):
    return vendor_chrono.build_export(punches_by_device)


def january_second_shift(employee, terminal):
    """Standard early shift the self check uses."""
    return Shape(employee, "2025-01-02 06:00", "2025-01-02 14:30", "2025-01-02 10:00", "2025-01-02 10:30",
                 terminal=terminal)


def week_of_shifts(employee, first_day_text, terminal, start_hhmm="06:00", length_h=8):
    """Five consecutive weekday shifts (Mon-Fri) starting on the given date text."""
    y, m, d = [int(x) for x in first_day_text.split("-")]
    base = date(y, m, d).toordinal()
    shapes = []
    sh, sm = [int(x) for x in start_hhmm.split(":")]
    for i in range(5):
        day = day_text(base + i)
        end_h = sh + length_h
        shapes.append(Shape(employee, "%s %02d:%02d" % (day, sh, sm), "%s %02d:%02d" % (day, end_h, sm),
                            terminal=terminal))
    return shapes


def describe(punches):
    return ["%s %s %s" % (p.terminal, p.employee, format_stamp(p.stamp)) for p in punches]


# Self check used by the engineers after touching a parser.
# ``run_all`` builds files with the bench rig, pushes them through the whole chain and compares the result
# with what was put in. It returns a list of failure messages; empty means all fine. It writes no files.


def check_kronor():
    problems = []
    shape = Shape("E10442", "2025-02-03 06:00", "2025-02-03 14:30", terminal="K301")
    punches = make_punches([shape])
    blob = render_kronor(punches, 301)
    got = vendor_kronor.decode_file(blob)
    if [(p.employee, p.stamp, p.kind) for p in got] != [(p.employee, p.stamp, p.kind) for p in punches]:
        problems.append("kronor: round trip changed the punches")
    damaged = bytearray(blob)
    damaged[-5] ^= 0xFF
    try:
        vendor_kronor.KronorDecoder(strict=True).decode(bytes(damaged))
        problems.append("kronor: damaged record was accepted")
    except FrameError:
        pass
    return problems


def check_tally():
    problems = []
    punches = make_punches([Shape("E10451", "2025-02-03 08:00", "2025-02-03 16:00", terminal="T09")])
    text = render_tally(punches, "T09")
    got = vendor_tally.parse_dump(text)
    if len(got["punches"]) != 2 or got["errors"]:
        problems.append("tally: expected 2 punches and no errors, got %r" % (got["errors"],))
    spoiled = text.replace("E10451", "E10452", 1)
    if not vendor_tally.parse_dump(spoiled)["errors"]:
        problems.append("tally: changed line passed its checksum")
    return problems


def check_pdq():
    problems = []
    punches = make_punches([Shape("E10460", "2025-02-03 08:00", "2025-02-03 16:00", terminal="PDQ-4")])
    got = vendor_pdq.parse_log(render_pdq(punches, "PDQ-4"))
    if len(got["punches"]) != 2 or got["errors"]:
        problems.append("pdq: parse failed %r" % (got["errors"],))
    return problems


def check_replay():
    problems = []
    a = Punch("T07", 1, "E10442", parse_stamp("2025-02-03 06:00"), IN, "TLY")
    b = Punch("T07", 2, "E10442", parse_stamp("2025-02-03 14:00"), OUT, "TLY")
    buf = ReplayBuffer()
    buf.add_batch([a, b], 1)
    buf.add_batch([a.copy(), b.copy()], 2)
    if len(buf.drain()) != 2 or buf.stats.retransmits != 2:
        problems.append("replay: retransmits not removed")
    return problems


def check_pairing():
    problems = []
    punches = [Punch("T07", 1, "E10442", parse_stamp("2025-02-03 22:00"), IN, "TLY"),
               Punch("T07", 2, "E10442", parse_stamp("2025-02-04 06:00"), OUT, "TLY")]
    pairs = pair_punches(punches)
    if len(pairs) != 1 or pairs[0].elapsed() != 480:
        problems.append("pairing: night shift not joined up")
    machine = PairingMachine()
    machine.feed(Punch("T07", 1, "E10443", parse_stamp("2025-02-03 06:00"), IN, "TLY"))
    machine.feed(Punch("T07", 2, "E10443", parse_stamp("2025-02-03 07:00"), IN, "TLY"))
    if len(machine.finish()) != 2:
        problems.append("pairing: double clock-in should give two pairs")
    return problems


def check_drift():
    problems = []
    book = DriftBook()
    book.add_points([SyncPoint("T07", parse_stamp("2025-02-01 00:00"), parse_stamp("2025-02-01 00:00")),
                     SyncPoint("T07", parse_stamp("2025-02-11 00:00"), parse_stamp("2025-02-11 00:10"))])
    p = Punch("T07", 1, "E10442", parse_stamp("2025-02-06 00:00"), IN, "TLY")
    book.correct(p)
    if p.stamp != parse_stamp("2025-02-06 00:05"):
        problems.append("drift: halfway point should move 5 minutes (5 of 10 days)")
    return problems


def check_whole_chain():
    problems = []
    shapes = [Shape("E10442", "2025-02-03 06:00", "2025-02-03 14:30", "2025-02-03 10:00",
                          "2025-02-03 10:30", terminal="K301")]
    blob = render_kronor(make_punches(shapes), 301, batch_no=7)
    roster, bad = export.load_roster("E10442,B1,2307\n")
    res = ingest.run([("K301_20250203_0700.bin", blob)], roster)
    texts = res.export.texts()
    if len(texts) != 1:
        problems.append("chain: expected one export line, got %d" % len(texts))
    return problems


def run_all():
    problems = []
    for fn in (check_kronor, check_tally, check_pdq, check_replay, check_pairing, check_drift,
               check_whole_chain):
        problems.extend(fn())
    return problems
