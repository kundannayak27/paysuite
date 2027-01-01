"""Kronor KT-series terminals: binary batch files.

Written 2015 for the first terminals and extended each time Kronor changed the file. Everything is a
class because that is how the original author liked it; the later additions (stream splitting, the
encoder used by the bench simulator) follow suit.

File layout, little endian::

    header  16 bytes   magic 'KT4\\0', format version, terminal number, record count, base year,
                       flags, batch number, CRC-16 of the record bytes
    record  16 bytes   badge u32, day u16, minute u16, kind u8, flags u8, seq u16, check u8, spare u8,
                       aux u16
    ...

``day`` counts days from 1 January of the header's base year. ``minute`` is minutes since midnight, wall
clock. ``check`` is the low byte of the sum of the other 15 bytes. ``aux`` holds the supervisor's badge
number for manual entries (kind bit 0x80).
"""

import struct
from datetime import date

from paysuite.core.dates import MINUTES_PER_DAY
from paysuite.timeclock import registry
from paysuite.timeclock.base import FrameError
from paysuite.timeclock.punch import (BRK_E, BRK_S, IN, OUT, F_QUIRK, F_REPLAYED, F_SUPERVISOR, Punch,
                                      normalise_staff_number)

MAGIC = b"KT4\x00"
HEADER_FORMAT = "<4sBHHHBHH"
RECORD_FORMAT = "<IHHBBHBBH"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
RECORD_SIZE = struct.calcsize(RECORD_FORMAT)

KIND_CODES = {1: IN, 2: OUT, 3: BRK_S, 4: BRK_E}
KIND_BYTES = dict((v, k) for k, v in KIND_CODES.items())
KIND_TEST = 9           # engineers' test punch, never real
KIND_MANUAL_BIT = 0x80

REC_REPLAYED = 0x01
REC_LOW_BATTERY = 0x02
REC_TAMPER = 0x04

HDR_BUFFERED = 0x01     # the whole batch came out of the offline buffer
HDR_PARTIAL = 0x02      # terminal ran out of memory, some punches lost

MAX_RECORDS = 4000      # the KT-400 has 64 KB; more than this in a header is rubbish


def crc16(data, seed=0xFFFF):
    """CRC-16/CCITT-FALSE, bit by bit. Slow, but the files are small."""
    crc = seed
    for byte in bytearray(data):
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def record_check(raw):
    """Check byte for a 16-byte record (the check byte itself is index 12 and counts as zero)."""
    total = 0
    for idx, byte in enumerate(bytearray(raw)):
        if idx != 12:
            total += byte
    return total & 0xFF


class KronorHeader(object):
    def __init__(self, terminal_no, count, base_year, flags, batch_no, fmt_version=3, crc=0):
        self.terminal_no = terminal_no
        self.count = count
        self.base_year = base_year
        self.flags = flags
        self.batch_no = batch_no
        self.fmt_version = fmt_version
        self.crc = crc

    @property
    def terminal_id(self):
        # the registry uses K + the number, so terminal 101 is K101
        return "K%d" % self.terminal_no

    @property
    def buffered(self):
        return bool(self.flags & HDR_BUFFERED)

    @property
    def partial(self):
        return bool(self.flags & HDR_PARTIAL)

    @classmethod
    def unpack(cls, blob, offset=0):
        if len(blob) - offset < HEADER_SIZE:
            raise FrameError("file shorter than a header (%d bytes)" % (len(blob) - offset))
        magic, ver, term, count, year, flags, batch, crc = struct.unpack_from(HEADER_FORMAT, blob, offset)
        if magic != MAGIC:
            raise FrameError("bad magic %r" % (magic,))
        if count > MAX_RECORDS:
            raise FrameError("record count %d is not believable" % count, terminal="K%d" % term)
        return cls(term, count, year, flags, batch, ver, crc)

    def pack(self):
        return struct.pack(HEADER_FORMAT, MAGIC, self.fmt_version, self.terminal_no, self.count,
                           self.base_year, self.flags, self.batch_no, self.crc)


class KronorRecord(object):
    def __init__(self, badge, day, minute, kind, flags, seq, aux=0, check=None):
        self.badge = badge
        self.day = day
        self.minute = minute
        self.kind = kind
        self.flags = flags
        self.seq = seq
        self.aux = aux
        self.check = check

    @property
    def manual(self):
        return bool(self.kind & KIND_MANUAL_BIT)

    @property
    def kind_code(self):
        return self.kind & 0x7F

    @classmethod
    def unpack(cls, raw):
        badge, day, minute, kind, flags, seq, check, _spare, aux = struct.unpack(RECORD_FORMAT, raw)
        return cls(badge, day, minute, kind, flags, seq, aux, check)

    def pack(self):
        raw = struct.pack(RECORD_FORMAT, self.badge, self.day, self.minute, self.kind, self.flags,
                          self.seq, 0, 0, self.aux)
        chk = record_check(raw)
        return raw[:12] + bytes(bytearray([chk])) + raw[13:]

    def check_ok(self, raw):
        return record_check(raw) == self.check

    def employee(self):
        return normalise_staff_number(str(self.badge))

    def supervisor(self):
        if not self.manual:
            return None
        return normalise_staff_number(str(self.aux))


class KronorBatch(object):
    """Result of decoding one batch: punches plus what we could not use and why."""

    def __init__(self, header):
        self.header = header
        self.punches = []
        self.rejects = []       # (record index, reason)
        self.warnings = []
        self.ignored = 0        # test punches

    @property
    def terminal(self):
        return self.header.terminal_id

    def summary(self):
        return "%s batch %d: %d punches, %d rejected, %d test" % (
            self.terminal, self.header.batch_no, len(self.punches), len(self.rejects), self.ignored)


class KronorDecoder(object):
    def __init__(self, quirks_lookup=None, strict=False):
        """``quirks_lookup`` is a callable taking a terminal id and returning its firmware quirks."""
        self.quirks_lookup = quirks_lookup or (lambda ident: registry.NO_QUIRKS)
        self.strict = strict

    # -- one batch --------------------------------------------------------------------------------
    def decode(self, blob, offset=0):
        """Decode the batch that starts at ``offset``. Returns (batch, offset of the next batch)."""
        header = KronorHeader.unpack(blob, offset)
        body_start = offset + HEADER_SIZE
        body_end = body_start + header.count * RECORD_SIZE
        batch = KronorBatch(header)
        if body_end > len(blob):
            have = (len(blob) - body_start) // RECORD_SIZE
            if self.strict:
                raise FrameError("header says %d records, file holds %d" % (header.count, have),
                                 terminal=header.terminal_id)
            batch.warnings.append("truncated: header says %d records, file holds %d" % (header.count, have))
            body_end = body_start + have * RECORD_SIZE
        body = blob[body_start:body_end]
        if header.crc and header.crc != crc16(body):
            msg = "record CRC mismatch"
            if self.strict:
                raise FrameError(msg, terminal=header.terminal_id)
            batch.warnings.append(msg)
        quirks = self.quirks_lookup(header.terminal_id)
        for idx in range(len(body) // RECORD_SIZE):
            raw = body[idx * RECORD_SIZE:(idx + 1) * RECORD_SIZE]
            self._one(batch, idx, raw, quirks)
        return batch, body_end

    def _one(self, batch, idx, raw, quirks):
        header = batch.header
        rec = KronorRecord.unpack(raw)
        if not rec.check_ok(raw):
            batch.rejects.append((idx, "record check byte"))
            return
        if rec.kind_code == KIND_TEST:
            batch.ignored += 1
            return
        kind = KIND_CODES.get(rec.kind_code)
        if kind is None:
            batch.rejects.append((idx, "unknown kind %d" % rec.kind_code))
            return
        emp = rec.employee()
        if emp is None:
            batch.rejects.append((idx, "badge %d is not a staff number" % rec.badge))
            return
        try:
            when = date(header.base_year, 1, 1).toordinal() + rec.day
        except (ValueError, OverflowError):
            batch.rejects.append((idx, "day %d out of range" % rec.day))
            return
        if rec.minute >= MINUTES_PER_DAY:
            batch.rejects.append((idx, "minute of day %d" % rec.minute))
            return
        raw_stamp = when * MINUTES_PER_DAY + rec.minute
        stamp = registry.fix_stamp(raw_stamp, quirks)
        kind2 = registry.fix_kind(kind, quirks)
        punch = Punch(header.terminal_id, rec.seq, emp, stamp, kind2, "KRN", raw_stamp=raw_stamp,
                      batch=header.batch_no)
        if stamp != raw_stamp or kind2 != kind:
            punch.tag(F_QUIRK)
        if rec.manual:
            punch.tag(F_SUPERVISOR)
            punch.note = "by %s" % (rec.supervisor() or "badge %d" % rec.aux)
        if (rec.flags & REC_REPLAYED) or header.buffered:
            punch.tag(F_REPLAYED)
        batch.punches.append(punch)

    # -- a whole file -----------------------------------------------------------------------------
    def decode_stream(self, blob):
        """Batches back to back, as the collector writes them. Stops quietly on trailing junk."""
        out = []
        offset = 0
        while offset < len(blob):
            if len(blob) - offset < HEADER_SIZE:
                break
            if blob[offset:offset + 4] != MAGIC:
                # collector pads with zeros to a 64 byte boundary
                if not any(bytearray(blob[offset:offset + 64])):
                    offset += 64
                    continue
                raise FrameError("unexpected bytes at offset %d" % offset)
            batch, offset = self.decode(blob, offset)
            out.append(batch)
        return out


class KronorEncoder(object):
    """Builds batch files. Only the bench simulator and the self check use this."""

    def __init__(self, terminal_no, base_year=2000, batch_no=1, fmt_version=3):
        self.terminal_no = terminal_no
        self.base_year = base_year
        self.batch_no = batch_no
        self.fmt_version = fmt_version
        self.records = []
        self.flags = 0

    def add(self, badge, when_day, minute, kind, seq, manual_by=0, flags=0):
        """``when_day`` is a day ordinal; ``kind`` one of IN/OUT/BRK_S/BRK_E or the number 9."""
        day = when_day - date(self.base_year, 1, 1).toordinal()
        code = kind if isinstance(kind, int) else KIND_BYTES[kind]
        if manual_by:
            code |= KIND_MANUAL_BIT
        self.records.append(KronorRecord(badge, day, minute, code, flags, seq, manual_by))
        return self

    def build(self):
        body = b"".join(rec.pack() for rec in self.records)
        header = KronorHeader(self.terminal_no, len(self.records), self.base_year, self.flags,
                              self.batch_no, self.fmt_version, crc16(body))
        return header.pack() + body


def decode_file(blob, quirks_lookup=None):
    """Convenience: all punches from a file, batches in file order."""
    punches = []
    for batch in KronorDecoder(quirks_lookup).decode_stream(blob):
        punches.extend(batch.punches)
    return punches


def decode_v1(blob):
    # the 1.x file had no CRC and 12 byte records. The last 1.x terminal was swapped out in 2017.
    raise NotImplementedError("Kronor v1 files are no longer supported")


def hex_dump(blob, per_line=16):
    """Support tool: records laid out in hex with the decoded fields beside them."""
    out = []
    try:
        header = KronorHeader.unpack(blob)
    except FrameError as exc:
        return ["not a Kronor file: %s" % exc.message]
    out.append("terminal %d batch %d records %d base year %d flags %02x" % (
        header.terminal_no, header.batch_no, header.count, header.base_year, header.flags))
    pos = HEADER_SIZE
    idx = 0
    while pos + RECORD_SIZE <= len(blob) and idx < header.count:
        raw = blob[pos:pos + RECORD_SIZE]
        rec = KronorRecord.unpack(raw)
        kind = KIND_CODES.get(rec.kind_code, "?%d" % rec.kind_code)
        out.append("%04d  %s  badge=%d day=%d min=%d %s%s seq=%d%s" % (
            idx, " ".join("%02x" % b for b in bytearray(raw)), rec.badge, rec.day, rec.minute, kind,
            "*" if rec.manual else "", rec.seq, "" if rec.check_ok(raw) else "  BAD CHECK"))
        pos += RECORD_SIZE
        idx += 1
    return out


def batch_numbers(batches):
    """Batch numbers in a decoded stream, plus the ones missing from the run (collector loses a file now and then)."""
    nums = sorted(b.header.batch_no for b in batches)
    missing = []
    for a, b in zip(nums, nums[1:]):
        missing.extend(range(a + 1, b))
    return nums, missing
