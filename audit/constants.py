"""Shared names and small tables for the audit package.

Kept in one place after the 2019 clean-up, when three modules each had their own spelling of the
same event kind ("RUN_CLOSE", "run-close" and "runclose").
"""

# ---- event kinds written to the trail -----------------------------------------------------------
EV_RUN_OPEN = "run.open"
EV_RUN_CLOSE = "run.close"
EV_RUN_REOPEN = "run.reopen"
EV_RATE_CHANGE = "rate.change"
EV_TABLE_CHANGE = "table.change"
EV_REPORT_ARCHIVED = "report.archived"
EV_REPORT_PURGED = "report.purged"
EV_SIGNOFF = "signoff.record"
EV_SIGNOFF_VOID = "signoff.void"
EV_EXTRACT = "extract.issued"
EV_ACCESS = "access.grant"
EV_REVOKE = "access.revoke"
EV_CHECK = "control.check"
EV_NOTE = "note"

ALL_EVENTS = (
    EV_RUN_OPEN, EV_RUN_CLOSE, EV_RUN_REOPEN, EV_RATE_CHANGE, EV_TABLE_CHANGE, EV_REPORT_ARCHIVED,
    EV_REPORT_PURGED, EV_SIGNOFF, EV_SIGNOFF_VOID, EV_EXTRACT, EV_ACCESS, EV_REVOKE, EV_CHECK, EV_NOTE,
)

# Old spellings still found in the 2017/2018 trail files. Mapped on load, never written.
LEGACY_EVENT_NAMES = {
    "RUN_OPEN": EV_RUN_OPEN,
    "RUN_CLOSE": EV_RUN_CLOSE,
    "run-close": EV_RUN_CLOSE,
    "runclose": EV_RUN_CLOSE,
    "RATE": EV_RATE_CHANGE,
    "TABLE": EV_TABLE_CHANGE,
    "SIGNOFF": EV_SIGNOFF,
}

# ---- roles used by the segregation checks -------------------------------------------------------
ROLE_CLERK = "clerk"
ROLE_SUPERVISOR = "supervisor"
ROLE_APPROVER = "approver"
ROLE_TABLE_OWNER = "table-owner"
ROLE_BACS = "bacs-release"
ROLE_AUDITOR = "auditor"
ROLE_ADMIN = "admin"

ALL_ROLES = (ROLE_CLERK, ROLE_SUPERVISOR, ROLE_APPROVER, ROLE_TABLE_OWNER, ROLE_BACS, ROLE_AUDITOR,
             ROLE_ADMIN)

# ---- severity levels for control findings ---------------------------------------------------------
SEV_INFO = 0
SEV_WARN = 1
SEV_FAIL = 2

SEVERITY_NAMES = {SEV_INFO: "info", SEV_WARN: "warn", SEV_FAIL: "FAIL"}

# ---- file naming ---------------------------------------------------------------------------------
TRAIL_SUFFIX = ".trl"
MANIFEST_NAME = "MANIFEST.sum"
ARCHIVE_INDEX_NAME = "index.tsv"

# The genesis hash: first record in any trail chains to this, never to nothing.
GENESIS = "0" * 64

# Fields that are not part of the hash (added after the fact, e.g. the line number on load).
UNHASHED_FIELDS = ("lineno",)

# Reasonable upper bound on a free-text field. The old trail files truncated at 120.
MAX_TEXT = 240


def severity_name(level):
    return SEVERITY_NAMES.get(level, "?%s" % level)


def clip(text, limit=MAX_TEXT):
    """Cut text to the limit, marking the cut."""
    if text is None:
        return ""
    text = str(text).replace("\n", " ").replace("\t", " ")
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."
