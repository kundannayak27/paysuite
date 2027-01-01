"""Integrity manifests for archive folders.

A manifest is a text file with one line per file: ``<digest>  <size>  <name>`` (two spaces, as the
old md5sum habit left us). The last line is ``# root <digest>`` over the sorted digests. Names are
relative to the manifest's folder and use forward slashes.
"""

import os
from collections import namedtuple

from paysuite.audit.constants import MANIFEST_NAME
from paysuite.audit.hashing import combine, digest_length, legacy_md5, sha256_file

Entry = namedtuple("Entry", "name size digest")
Finding = namedtuple("Finding", "kind name detail")

F_MISSING = "missing"
F_CHANGED = "changed"
F_EXTRA = "extra"
F_SIZE = "size"
F_BADLINE = "badline"
F_ROOT = "root"

SKIP_NAMES = (MANIFEST_NAME, MANIFEST_NAME + ".part", ".DS_Store", "Thumbs.db")


def _walk(folder):
    for here, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            if name in SKIP_NAMES:
                continue
            full = os.path.join(here, name)
            yield os.path.relpath(full, folder).replace(os.sep, "/"), full


def build(folder):
    """Entries for every file under ``folder`` except the manifest itself."""
    entries = []
    for rel, full in _walk(folder):
        entries.append(Entry(rel, os.path.getsize(full), sha256_file(full)))
    return entries


def root_of(entries):
    return combine([e.digest for e in sorted(entries, key=lambda e: e.name)])


def to_text(entries):
    lines = []
    for e in sorted(entries, key=lambda e: e.name):
        lines.append("%s  %d  %s" % (e.digest, e.size, e.name))
    lines.append("# root %s" % root_of(entries))
    return "\n".join(lines) + "\n"


def parse(text):
    """(entries, stated_root, bad_lines)."""
    entries = []
    root = None
    bad = []
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        if raw.startswith("# root "):
            root = raw[7:].strip()
            continue
        if raw.startswith("#"):
            continue
        parts = raw.split("  ", 2)
        if len(parts) != 3 or not parts[1].isdigit() or digest_length(parts[0]) is None:
            bad.append(n)
            continue
        entries.append(Entry(parts[2], int(parts[1]), parts[0]))
    return entries, root, bad


def write(folder):
    """Write the manifest for ``folder`` and return (path, entries)."""
    entries = build(folder)
    path = os.path.join(folder, MANIFEST_NAME)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(to_text(entries))
    os.replace(tmp, path)
    return path, entries


def read(folder):
    path = os.path.join(folder, MANIFEST_NAME)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as handle:
        return parse(handle.read())


def check(folder):
    """List of Finding for the folder against its manifest. Empty means it matches exactly."""
    loaded = read(folder)
    if loaded is None:
        return [Finding(F_MISSING, MANIFEST_NAME, "no manifest in this folder")]
    entries, stated_root, bad = loaded
    found = [Finding(F_BADLINE, "line %d" % n, "cannot read manifest line") for n in bad]
    listed = set()
    for e in entries:
        listed.add(e.name)
        full = os.path.join(folder, e.name.replace("/", os.sep))
        if not os.path.exists(full):
            found.append(Finding(F_MISSING, e.name, "listed but not on disk"))
            continue
        if os.path.getsize(full) != e.size:
            found.append(Finding(F_SIZE, e.name, "size %d, manifest says %d" % (
                os.path.getsize(full), e.size)))
        kind = digest_length(e.digest)
        now = legacy_md5(full) if kind == "md5" else sha256_file(full)
        if now != e.digest:
            found.append(Finding(F_CHANGED, e.name, "content differs from manifest"))
    for rel, _full in _walk(folder):
        if rel not in listed:
            found.append(Finding(F_EXTRA, rel, "on disk but not in manifest"))
    if stated_root is not None and all(digest_length(e.digest) == "sha256" for e in entries):
        if stated_root != root_of(entries):
            found.append(Finding(F_ROOT, "root", "root line does not match entries"))
    return found


def compare(old_entries, new_entries):
    """What changed between two manifests: (added, removed, changed) lists of names."""
    old = dict((e.name, e) for e in old_entries)
    new = dict((e.name, e) for e in new_entries)
    added = sorted(n for n in new if n not in old)
    removed = sorted(n for n in old if n not in new)
    changed = sorted(n for n in new if n in old and new[n].digest != old[n].digest)
    return added, removed, changed


def total_size(entries):
    return sum(e.size for e in entries)


def by_extension(entries):
    out = {}
    for e in entries:
        ext = os.path.splitext(e.name)[1].lower() or "(none)"
        out[ext] = out.get(ext, 0) + 1
    return out


def render_findings(found):
    if not found:
        return ["manifest ok"]
    return ["%-8s %-40s %s" % (f.kind, f.name, f.detail) for f in found]


def upgrade_md5_entries(folder):
    """Rewrite a manifest so that old MD5 lines become SHA-256, but only for files that still match.

    Files whose MD5 no longer matches are left as they are so the damage stays visible.
    Returns the names upgraded.
    """
    loaded = read(folder)
    if loaded is None:
        return []
    entries, _root, _bad = loaded
    out = []
    upgraded = []
    for e in entries:
        full = os.path.join(folder, e.name.replace("/", os.sep))
        if digest_length(e.digest) == "md5" and os.path.exists(full) and legacy_md5(full) == e.digest:
            out.append(Entry(e.name, e.size, sha256_file(full)))
            upgraded.append(e.name)
        else:
            out.append(e)
    path = os.path.join(folder, MANIFEST_NAME)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(to_text(out))
    return upgraded
