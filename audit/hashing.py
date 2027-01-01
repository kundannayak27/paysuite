"""Hash helpers for the trail and the archive manifests.

SHA-256 throughout since 2018. The first version (2017) used MD5 for the manifests; ``legacy_md5``
below is only here so that the old manifests can still be checked, and must never be used to write.
"""

import hashlib
import os

from paysuite.audit.constants import ALL_EVENTS, GENESIS

_BLOCK = 65536


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    """Hex digest of a file, read in blocks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(_BLOCK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def legacy_md5(path):
    """MD5 of a file. Verification of pre-2018 manifests only."""
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(_BLOCK), b""):
            digest.update(block)
    return digest.hexdigest()


def digest_length(hex_text):
    """32 means an old MD5 manifest, 64 a SHA-256 one, anything else is damage."""
    if len(hex_text) == 32:
        return "md5"
    if len(hex_text) == 64:
        return "sha256"
    return None


def chain_hash(previous, body):
    """Hash of a trail record: previous record's hash joined to this record's body text.

    The separator is a pipe character. It was a colon until 2017-11 but colons turn up in
    timestamps, so the first week's records are checked with ``chain_hash_v0``.
    """
    return sha256_text(previous + "|" + body)


def chain_hash_v0(previous, body):
    return sha256_text(previous + ":" + body)


def is_hex64(text):
    if len(text) != 64:
        return False
    for ch in text:
        if ch not in "0123456789abcdef":
            return False
    return True


def combine(hashes):
    """One digest standing for an ordered list of digests (used for archive roots)."""
    acc = GENESIS
    for item in hashes:
        acc = sha256_text(acc + item)
    return acc


def merkle_root(leaves):
    """Binary merkle root. An odd node out is paired with itself.

    TODO: the external auditors asked for this in 2021, then went with the flat ``combine`` anyway.
    Kept because the 2022 archive roots were written with it.
    """
    if not leaves:
        return GENESIS
    level = list(leaves)
    while len(level) > 1:
        nxt = []
        for i in range(0, len(level), 2):
            left = level[i]
            right = level[i + 1] if i + 1 < len(level) else left
            nxt.append(sha256_text(left + right))
        level = nxt
    return level[0]


def short(hex_text, n=12):
    return hex_text[:n]


# ---- version 1 leftovers (2017), kept for the three jobs that still call them ----------------

def old_digest(text):
    """MD5 hex of a text. Replaced by hashing.sha256_text in 2018."""
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def log_line(stamp, who, what, detail):
    """Replaced by trail.append. The 2017 format: pipe separated, no escaping (so pipes in the detail
    broke the line -- the 2018 clean-up replaced them with slashes on load, see ``read_old``)."""
    return "|".join([stamp, who, what, detail])


def read_old(text):
    """List of dicts from 2017 log text."""
    out = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        parts = raw.split("|")
        stamp = parts[0] if parts else ""
        who = parts[1] if len(parts) > 1 else ""
        what = parts[2] if len(parts) > 2 else ""
        detail = "/".join(parts[3:]) if len(parts) > 3 else ""
        out.append({"stamp": stamp, "who": who, "what": what, "detail": detail})
    return out


def old_chain(records):
    """The 2017 'chain': md5 of the previous digest plus the line. Returns the list of digests."""
    prev = GENESIS[:32]
    out = []
    for rec in records:
        prev = old_digest(prev + log_line(rec["stamp"], rec["who"], rec["what"], rec["detail"]))
        out.append(prev)
    return out


def old_chain_ok(records, digests):
    return old_chain(records) == list(digests)


def check_md5_manifest(folder, name="MANIFEST.md5"):
    """Check a 2017 manifest (``<md5>  <name>`` lines). Returns names that do not match."""
    path = os.path.join(folder, name)
    bad = []
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            raw = raw.strip()
            if not raw:
                continue
            digest, _, fname = raw.partition("  ")
            full = os.path.join(folder, fname)
            if not os.path.exists(full) or legacy_md5(full) != digest:
                bad.append(fname)
    return bad


def known_what(text):
    """Whether an old 'what' field is one of the current kinds (it rarely is; see constants)."""
    return text in ALL_EVENTS


def two_eyes(first_user, second_user):
    """The 2017 segregation check: two different people. Replaced by sod.check_run."""
    return first_user != second_user


def compare_gross(old_total, new_total, pct=10):
    """The 2017 run comparison: total gross only. Replaced by runcompare.compare.

    Returns True when the movement is within pct percent. Note it divides by the *new* total, which
    was a mistake that nobody corrected because the answers were always close enough.
    """
    if new_total == 0:
        return old_total == 0
    return abs(new_total - old_total) * 100 <= pct * new_total


def keep_months(kind):
    """The 2017 retention table, before the statute basis was added. Do not use."""
    return {"register": 72, "payslips": 72, "bacs": 72}.get(kind, 36)
