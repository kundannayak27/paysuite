"""The admin store: a directory of small JSON files, one per register.

    sites.json        site register (name, region, location allowance)
    costcentres.json  cost centre register (finance owns the codes, we keep notes against them)
    grades.json       grade register (rate in pence, night percentage, overtime exemption)
    users.json        who may run what
    payruns.json      pay run schedule records
    reruns.json       re-run requests
    ytd/              year-to-date files, one per tax year (read by 'inspect')
    backup/           rotated copies made by 'maint backup'

A register that has no file yet is seeded from the suite's own tables the first time it is read, so a
brand new store is usable straight away.  Seeding does not write anything; the file appears on the
first save.
"""

import json
import os
import shutil

from paysuite.tables import cost_centres as cc_table
from paysuite.tables import grades as grade_table
from paysuite.tables import sites as site_table

NAMES = ("sites", "costcentres", "grades", "users", "payruns", "reruns")

LOCK_NAME = ".store.lock"


class StoreError(Exception):
    pass


class StoreLocked(StoreError):
    pass


def _seed_sites():
    out = {}
    for code in sorted(site_table.SITE_NAMES):
        out[code] = {
            "name": site_table.SITE_NAMES[code],
            "region": site_table.region_of(code),
            "allowance": site_table.allowance_for(code),
            "active": True,
            "note": "",
        }
    return out


def _seed_costcentres():
    out = {}
    for code in cc_table.all_codes():
        out[code] = {"name": cc_table.COST_CENTRES[code], "status": "open", "owner": "", "note": ""}
    for code in sorted(cc_table.CLOSED):
        out[code] = {"name": cc_table.CLOSED[code], "status": "closed", "owner": "", "note": ""}
    return out


def _seed_grades():
    out = {}
    for code in sorted(grade_table.GRADE_RATES):
        out[code] = {
            "rate": grade_table.hourly_rate(code),
            "name": grade_table.describe(code),
            "night_pct": grade_table.NIGHT_GRADE_PERCENT.get(code),
            "ot_exempt": grade_table.is_exempt(code),
        }
    return out


def _seed_users():
    return {
        "admin": {"name": "Payroll administrator", "role": "payroll_admin", "active": True,
                  "sites": [], "created": "2018-04-09"},
    }


SEEDERS = {
    "sites": _seed_sites,
    "costcentres": _seed_costcentres,
    "grades": _seed_grades,
    "users": _seed_users,
    "payruns": list,
    "reruns": list,
}


class AdminStore(object):
    """Reads and writes the registers.  Keeps what it has read in memory until ``drop``."""

    def __init__(self, root):
        self.root = root
        self._cache = {}
        self._dirty = set()
        self._held = False

    # ---- paths -----------------------------------------------------------------------------

    def path_for(self, name):
        if name not in NAMES:
            raise StoreError("no such register: %s" % name)
        return os.path.join(self.root, name + ".json")

    def ytd_dir(self):
        return os.path.join(self.root, "ytd")

    def backup_dir(self):
        return os.path.join(self.root, "backup")

    def exists(self):
        return os.path.isdir(self.root)

    # ---- load / save -----------------------------------------------------------------------

    def load(self, name):
        if name in self._cache:
            return self._cache[name]
        path = self.path_for(name)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
            except ValueError as exc:
                raise StoreError("%s is damaged: %s" % (path, exc))
        else:
            data = SEEDERS[name]()
        self._cache[name] = data
        return data

    def touch(self, name):
        """Mark a register as changed; call after editing what ``load`` returned."""
        if name not in self._cache:
            raise StoreError("touch of %s before load" % name)
        self._dirty.add(name)

    def save(self, name):
        data = self._cache.get(name)
        if data is None:
            raise StoreError("nothing loaded for %s" % name)
        if not os.path.isdir(self.root):
            os.makedirs(self.root)
        path = self.path_for(name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, path)
        self._dirty.discard(name)

    def flush(self):
        """Save every register touched since the last flush. Returns the names written."""
        written = sorted(self._dirty)
        for name in written:
            self.save(name)
        return written

    def drop(self):
        self._cache = {}
        self._dirty = set()

    def has_file(self, name):
        return os.path.isfile(self.path_for(name))

    # ---- lock ------------------------------------------------------------------------------

    def acquire(self):
        """Take the store lock. A leftover lock from a crashed run has to be removed by hand
        ('maint unlock') -- we never guess whether the other run is still alive."""
        if not os.path.isdir(self.root):
            os.makedirs(self.root)
        lock = os.path.join(self.root, LOCK_NAME)
        try:
            handle = open(lock, "x", encoding="utf-8")
        except FileExistsError:
            raise StoreLocked("store is locked (%s); if no one is running the tool use 'maint unlock'"
                              % lock)
        handle.write("held\n")
        handle.close()
        self._held = True

    def release(self):
        if not self._held:
            return
        lock = os.path.join(self.root, LOCK_NAME)
        if os.path.exists(lock):
            os.remove(lock)
        self._held = False

    def is_locked(self):
        return os.path.exists(os.path.join(self.root, LOCK_NAME))

    def force_unlock(self):
        lock = os.path.join(self.root, LOCK_NAME)
        if os.path.exists(lock):
            os.remove(lock)
            return True
        return False

    # ---- backups ---------------------------------------------------------------------------

    def backup(self, keep):
        """Copy every register file that exists into backup/ as <name>.<n>.json, newest n = 1.
        Older copies shift up and anything past ``keep`` is dropped.  Returns the files copied."""
        copied = []
        bdir = self.backup_dir()
        for name in NAMES:
            src = self.path_for(name)
            if not os.path.isfile(src):
                continue
            if not os.path.isdir(bdir):
                os.makedirs(bdir)
            for n in range(keep, 0, -1):
                old = os.path.join(bdir, "%s.%d.json" % (name, n))
                if not os.path.exists(old):
                    continue
                if n >= keep:
                    os.remove(old)
                else:
                    os.replace(old, os.path.join(bdir, "%s.%d.json" % (name, n + 1)))
            shutil.copyfile(src, os.path.join(bdir, "%s.1.json" % name))
            copied.append(name)
        return copied

    def list_backups(self):
        bdir = self.backup_dir()
        if not os.path.isdir(bdir):
            return []
        out = []
        for entry in sorted(os.listdir(bdir)):
            if entry.endswith(".json"):
                out.append((entry, os.path.getsize(os.path.join(bdir, entry))))
        return out

    def restore(self, name, generation):
        src = os.path.join(self.backup_dir(), "%s.%d.json" % (name, generation))
        if not os.path.isfile(src):
            raise StoreError("no backup %s generation %d" % (name, generation))
        shutil.copyfile(src, self.path_for(name))
        self._cache.pop(name, None)
        self._dirty.discard(name)

    # ---- year-to-date files ----------------------------------------------------------------

    def ytd_files(self):
        """(tax year text, path) for every ytd/ytd_<year>.csv, oldest first."""
        folder = self.ytd_dir()
        if not os.path.isdir(folder):
            return []
        found = []
        for entry in sorted(os.listdir(folder)):
            if entry.startswith("ytd_") and entry.endswith(".csv"):
                found.append((entry[4:-4], os.path.join(folder, entry)))
        return found


# -----------------------------------------------------------------------------------------------
# helpers used by several command modules
# -----------------------------------------------------------------------------------------------

def next_serial(records, key="id"):
    """Next whole-number id for a list of records that carry numeric ``key`` values."""
    best = 0
    for rec in records:
        value = rec.get(key)
        if isinstance(value, int) and value > best:
            best = value
    return best + 1


def find_by(records, key, value):
    for rec in records:
        if rec.get(key) == value:
            return rec
    return None


def normalise_code(text):
    """Upper-case and trim a code typed on the command line."""
    return text.strip().upper()


def summary_counts(store):
    """One line per register: (name, count, on_disk). Used by 'maint status'."""
    out = []
    for name in NAMES:
        data = store.load(name)
        out.append((name, len(data), store.has_file(name)))
    return out
