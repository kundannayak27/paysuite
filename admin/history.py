"""Command history log.

One line per command run, appended to the file whose path the caller gives us:

    2022-11-03T09:14:55|jsmith|sites add|--code MAN3 --name Trafford|ok

Fields are separated by '|'; any '|' inside a field is written as '/' so a line always splits into
exactly five parts.  The log is never rewritten except by 'history trim'.
"""

import os
import time

FIELD_SEP = "|"
MAX_FIELD = 300

OK = "ok"
FAILED = "failed"
DENIED = "denied"
CANCELLED = "cancelled"

OUTCOMES = (OK, FAILED, DENIED, CANCELLED)


class HistoryLog(object):
    """Appends entries. ``path`` of None or '' switches logging off."""

    def __init__(self, path, log_reads=False, clock=None):
        self.path = path or None
        self.log_reads = log_reads
        self._clock = clock or time.localtime
        self.count = 0

    def enabled(self):
        return self.path is not None

    def _stamp(self):
        return time.strftime("%Y-%m-%dT%H:%M:%S", self._clock())

    def record(self, user, command, argtext, outcome, read_only=False):
        if not self.enabled():
            return False
        if read_only and not self.log_reads:
            return False
        line = FIELD_SEP.join([
            self._stamp(),
            clean_field(user or "-"),
            clean_field(command),
            clean_field(argtext),
            outcome,
        ])
        folder = os.path.dirname(self.path)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder)
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        self.count += 1
        return True


def clean_field(text):
    text = str(text).replace("\n", " ").replace("\r", " ").replace(FIELD_SEP, "/")
    if len(text) > MAX_FIELD:
        text = text[:MAX_FIELD - 3] + "..."
    return text


def argument_text(argv):
    """The command line as one string for the log. Values that follow --password-ish words are
    blanked; there are none today but the habit stays."""
    out = []
    hide_next = False
    for word in argv:
        if hide_next:
            out.append("****")
            hide_next = False
            continue
        out.append(word)
        if word in ("--password", "--secret", "--token"):
            hide_next = True
    return " ".join(out)


def parse_line(line):
    """Split one log line into a dict, or None when it is not a history line."""
    line = line.rstrip("\n")
    parts = line.split(FIELD_SEP)
    if len(parts) != 5:
        return None
    return {"when": parts[0], "user": parts[1], "command": parts[2], "args": parts[3], "outcome": parts[4]}


def read_entries(path):
    """All parseable entries, oldest first. Unparseable lines are skipped (they come from the 2019
    format, which had no outcome column)."""
    if not path or not os.path.isfile(path):
        return []
    entries = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            rec = parse_line(line)
            if rec is not None:
                entries.append(rec)
    return entries


def filter_entries(entries, user=None, command=None, outcome=None, since=None):
    """``since`` is an ISO date text; entries stamped before it are dropped."""
    out = []
    for rec in entries:
        if user and rec["user"] != user:
            continue
        if command and not rec["command"].startswith(command):
            continue
        if outcome and rec["outcome"] != outcome:
            continue
        if since and rec["when"][:10] < since:
            continue
        out.append(rec)
    return out


def tail(entries, count):
    if count <= 0:
        return []
    return entries[-count:]


def per_user_counts(entries):
    counts = {}
    for rec in entries:
        counts[rec["user"]] = counts.get(rec["user"], 0) + 1
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))


def per_day_counts(entries):
    counts = {}
    for rec in entries:
        day = rec["when"][:10]
        counts[day] = counts.get(day, 0) + 1
    return sorted(counts.items())


def trim(path, keep):
    """Keep only the last ``keep`` lines of the file. Returns how many lines were dropped.
    Written to a temp file first so a full disk cannot eat the log."""
    if not os.path.isfile(path):
        return 0
    with open(path, "r", encoding="utf-8") as handle:
        lines = handle.readlines()
    if len(lines) <= keep:
        return 0
    dropped = len(lines) - keep
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.writelines(lines[dropped:])
    os.replace(tmp, path)
    return dropped


def last_failure(entries):
    for rec in reversed(entries):
        if rec["outcome"] in (FAILED, DENIED):
            return rec
    return None


def per_command_counts(entries):
    """How often each command group ran: {'sites': 12, ...}, busiest first as a list of pairs."""
    counts = {}
    for rec in entries:
        group = rec["command"].split(" ", 1)[0]
        counts[group] = counts.get(group, 0) + 1
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))


def outcome_counts(entries):
    counts = dict((o, 0) for o in OUTCOMES)
    for rec in entries:
        counts[rec["outcome"]] = counts.get(rec["outcome"], 0) + 1
    return counts


def busiest_day(entries):
    days = per_day_counts(entries)
    if not days:
        return None
    return max(days, key=lambda pair: (pair[1], pair[0]))
