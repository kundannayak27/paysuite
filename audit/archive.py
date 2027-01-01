"""Report archive.

The only class-based module in the package. It was a set of functions until 2020 when the auditors
wanted to see "the archive" as one thing with a lock on it; the class is mostly those old functions
with ``self`` bolted on, which is why some methods look odd.

Layout under the archive root::

    <root>/index.tsv                      one line per stored report
    <root>/<period>/<kind>/<file>         the reports themselves
    <root>/<period>/MANIFEST.sum          written by seal()

A sealed period refuses new files. Reopening one needs a reason and leaves a record in the trail.
"""

import os
from collections import namedtuple

from paysuite.audit import manifest
from paysuite.audit.constants import (
    ARCHIVE_INDEX_NAME, EV_REPORT_ARCHIVED, EV_REPORT_PURGED, EV_RUN_CLOSE, EV_RUN_REOPEN, clip,
)
from paysuite.audit.hashing import sha256_file, sha256_text
from paysuite.audit.trail import append
from paysuite.core.dates import parse_stamp

IndexRow = namedtuple("IndexRow", "period kind name size digest stamp actor hold")

KINDS = ("register", "payslips", "costing", "bacs", "exceptions", "accruals", "extract", "other")


class ArchiveError(Exception):
    pass


class SealedError(ArchiveError):
    pass


class ReportArchive(object):
    """A folder of period reports with an index, per-period seals and an optional trail."""

    def __init__(self, root, trail=None, actor="archive"):
        self.root = root
        self.trail = trail
        self.actor = actor
        self._rows = None
        self._sealed = set()
        self._stamp = None
        self._loaded_seals = False

    # ---- setup -----------------------------------------------------------------------------------
    def open(self):
        """Create the root if need be and read the index."""
        if not os.path.isdir(self.root):
            os.makedirs(self.root)
        self._read_index()
        self._read_seals()
        return self

    def set_clock(self, stamp):
        """Stamp text used for records until the next call. The archive has no clock of its own."""
        if parse_stamp(stamp) is None:
            raise ArchiveError("bad stamp %r" % (stamp,))
        self._stamp = stamp

    def _now(self):
        if self._stamp is None:
            raise ArchiveError("set_clock() has not been called")
        return self._stamp

    # ---- index -----------------------------------------------------------------------------------
    @property
    def index_path(self):
        return os.path.join(self.root, ARCHIVE_INDEX_NAME)

    def _read_index(self):
        self._rows = []
        if not os.path.exists(self.index_path):
            return
        with open(self.index_path, encoding="utf-8") as handle:
            for raw in handle:
                raw = raw.rstrip("\n")
                if not raw or raw.startswith("#"):
                    continue
                parts = raw.split("\t")
                if len(parts) == 7:      # rows before the hold column was added
                    parts.append("")
                if len(parts) != 8:
                    continue
                try:
                    size = int(parts[3])
                except ValueError:
                    continue
                self._rows.append(IndexRow(parts[0], parts[1], parts[2], size, parts[4], parts[5],
                                           parts[6], parts[7]))

    def _write_index(self):
        tmp = self.index_path + ".part"
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write("# period\tkind\tname\tsize\tdigest\tstamp\tactor\thold\n")
            for row in self._rows:
                handle.write("\t".join([row.period, row.kind, row.name, str(row.size), row.digest,
                                        row.stamp, row.actor, row.hold]) + "\n")
        os.replace(tmp, self.index_path)

    def _read_seals(self):
        self._sealed = set()
        if not os.path.isdir(self.root):
            return
        for name in os.listdir(self.root):
            if os.path.exists(os.path.join(self.root, name, "MANIFEST.sum")):
                self._sealed.add(name)

    # ---- paths -----------------------------------------------------------------------------------
    def period_dir(self, period):
        return os.path.join(self.root, period)

    def path_of(self, period, kind, name):
        return os.path.join(self.root, period, kind, name)

    @staticmethod
    def _check_part(text, what):
        if not text or "/" in text or "\\" in text or text.startswith("."):
            raise ArchiveError("bad %s %r" % (what, text))

    # ---- storing ---------------------------------------------------------------------------------
    def store_text(self, period, kind, name, text, actor=None):
        """Store a report given as text (UTF-8). Returns the IndexRow."""
        return self._store(period, kind, name, text.encode("utf-8"), actor)

    def store_file(self, period, kind, source_path, actor=None):
        with open(source_path, "rb") as handle:
            data = handle.read()
        return self._store(period, kind, os.path.basename(source_path), data, actor)

    def _store(self, period, kind, name, data, actor):
        self._check_part(period, "period")
        self._check_part(kind, "kind")
        self._check_part(name, "file name")
        if kind not in KINDS:
            raise ArchiveError("unknown report kind %r" % kind)
        if period in self._sealed:
            raise SealedError("period %s is sealed" % period)
        if self.find(period, kind, name) is not None:
            raise ArchiveError("%s/%s/%s already stored; reports are not overwritten" % (
                period, kind, name))
        target = self.path_of(period, kind, name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(data)
        row = IndexRow(period, kind, name, len(data), sha256_file(target), self._now(),
                       actor or self.actor, "")
        self._rows.append(row)
        self._write_index()
        self._note(EV_REPORT_ARCHIVED, "%s/%s/%s" % (period, kind, name),
                   "%d bytes sha %s" % (len(data), row.digest[:12]), actor)
        return row

    def _note(self, kind, subject, detail, actor=None):
        if self.trail is None:
            return
        self.trail = append(self.trail, self._now(), actor or self.actor, kind, subject, detail)

    # ---- reading ---------------------------------------------------------------------------------
    def rows(self):
        return list(self._rows)

    def find(self, period, kind, name):
        for row in self._rows:
            if row.period == period and row.kind == kind and row.name == name:
                return row
        return None

    def fetch_text(self, period, kind, name):
        if self.find(period, kind, name) is None:
            raise ArchiveError("not in the index: %s/%s/%s" % (period, kind, name))
        with open(self.path_of(period, kind, name), encoding="utf-8") as handle:
            return handle.read()

    def periods(self):
        return sorted(set(r.period for r in self._rows))

    def kinds_in(self, period):
        return sorted(set(r.kind for r in self._rows if r.period == period))

    def rows_for(self, period=None, kind=None):
        out = []
        for row in self._rows:
            if period is not None and row.period != period:
                continue
            if kind is not None and row.kind != kind:
                continue
            out.append(row)
        return out

    def is_sealed(self, period):
        return period in self._sealed

    # ---- sealing ---------------------------------------------------------------------------------
    def seal(self, period, actor=None):
        """Write the period's manifest. After this the period takes no new reports."""
        if not os.path.isdir(self.period_dir(period)):
            raise ArchiveError("no such period %s" % period)
        if period in self._sealed:
            raise SealedError("period %s is already sealed" % period)
        path, entries = manifest.write(self.period_dir(period))
        self._sealed.add(period)
        self._note(EV_RUN_CLOSE, "archive:%s" % period,
                   "sealed %d files root %s" % (len(entries), manifest.root_of(entries)[:12]), actor)
        return entries

    def reopen(self, period, reason, actor=None):
        """Remove a period's seal. The reason is mandatory; the old manifest is kept beside it."""
        if period not in self._sealed:
            raise ArchiveError("period %s is not sealed" % period)
        reason = clip(reason, 120).strip()
        if len(reason) < 8:
            raise ArchiveError("give a proper reason for reopening %s" % period)
        folder = self.period_dir(period)
        old = os.path.join(folder, "MANIFEST.sum")
        keep = os.path.join(folder, "MANIFEST.sum.reopened-%s" % self._now().replace(" ", "T").replace(
            ":", ""))
        os.replace(old, keep)
        self._sealed.discard(period)
        self._note(EV_RUN_REOPEN, "archive:%s" % period, reason, actor)
        return keep

    def verify(self, period):
        """Manifest findings plus index-versus-disk findings for one period."""
        found = []
        if period in self._sealed:
            found.extend(manifest.check(self.period_dir(period)))
        for row in self.rows_for(period=period):
            full = self.path_of(row.period, row.kind, row.name)
            if not os.path.exists(full):
                found.append(manifest.Finding(manifest.F_MISSING, row.kind + "/" + row.name,
                                              "in the index, not on disk"))
            elif sha256_file(full) != row.digest:
                found.append(manifest.Finding(manifest.F_CHANGED, row.kind + "/" + row.name,
                                              "differs from the index digest"))
        return found

    def verify_all(self):
        out = {}
        for period in self.periods():
            out[period] = self.verify(period)
        return out

    # ---- holds and removal -----------------------------------------------------------------------
    def place_hold(self, period, kind, name, reason):
        """Mark a report as held (legal or audit). Held reports are skipped by the purge."""
        row = self.find(period, kind, name)
        if row is None:
            raise ArchiveError("not in the index")
        tag = clip(reason, 40).replace("\t", " ") or "hold"
        self._replace_row(row, row._replace(hold=tag))
        self._note(EV_REPORT_ARCHIVED, "%s/%s/%s" % (period, kind, name), "hold: " + tag)

    def release_hold(self, period, kind, name):
        row = self.find(period, kind, name)
        if row is None or not row.hold:
            return False
        self._replace_row(row, row._replace(hold=""))
        self._note(EV_REPORT_ARCHIVED, "%s/%s/%s" % (period, kind, name), "hold released")
        return True

    def _replace_row(self, old, new):
        self._rows[self._rows.index(old)] = new
        self._write_index()

    def remove(self, period, kind, name, reason):
        """Delete a stored report. Refused for sealed periods and held reports."""
        row = self.find(period, kind, name)
        if row is None:
            raise ArchiveError("not in the index")
        if period in self._sealed:
            raise SealedError("period %s is sealed; reopen it first" % period)
        if row.hold:
            raise ArchiveError("held: %s" % row.hold)
        full = self.path_of(period, kind, name)
        if os.path.exists(full):
            os.remove(full)
        self._rows.remove(row)
        self._write_index()
        self._note(EV_REPORT_PURGED, "%s/%s/%s" % (period, kind, name), clip(reason, 100))
        return row

    # ---- reporting -------------------------------------------------------------------------------
    def stats(self):
        """Counts and bytes per period."""
        out = {}
        for row in self._rows:
            count, size = out.get(row.period, (0, 0))
            out[row.period] = (count + 1, size + row.size)
        return out

    def digest_of_index(self):
        """One digest over the whole index, for pinning in the trail."""
        body = "\n".join("|".join([r.period, r.kind, r.name, r.digest]) for r in sorted(self._rows))
        return sha256_text(body)

    def describe(self):
        lines = ["archive %s: %d reports in %d periods" % (self.root, len(self._rows),
                                                             len(self.periods()))]
        for period, (count, size) in sorted(self.stats().items()):
            mark = "sealed" if period in self._sealed else "open"
            lines.append("  %-10s %4d files %9d bytes  %s" % (period, count, size, mark))
        return lines

    def last_stored(self):
        if not self._rows:
            return None
        return max(self._rows, key=lambda r: (parse_stamp(r.stamp) or 0))

    # ---- compatibility ---------------------------------------------------------------------------
    def store(self, period, kind, name, text):
        """Old name for store_text, from before binary reports. Do not use in new code."""
        return self.store_text(period, kind, name, text)

    def close(self):
        """Nothing to release; kept because the 2020 batch job calls it."""
        self._rows = None
