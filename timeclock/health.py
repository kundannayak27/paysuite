"""Terminal health reports.

Facilities want one page a day that says which terminals need a visit. Each terminal gets numbers from
the run (punches, rejects, duplicates, gaps, battery, drift, reboots, how long since it last said
anything) and a status of OK, WARN or FAIL from the threshold table.
"""

from paysuite.tables import sites
from paysuite.timeclock.base import format_stamp

STATUS_OK = "OK"
STATUS_WARN = "WARN"
STATUS_FAIL = "FAIL"
_RANK = {STATUS_OK: 0, STATUS_WARN: 1, STATUS_FAIL: 2}

# name -> (warn at, fail at). Higher is worse unless the name is in LOWER_IS_WORSE.
THRESHOLDS = {
    "reject_pct": (2.0, 8.0),
    "duplicate_pct": (5.0, 15.0),
    "missing_seq": (1, 25),
    "drift_min": (3, 10),
    "reboots": (2, 5),
    "silent_hours": (12, 36),
    "battery_pct": (30, 10),
    "battery_volts": (3.4, 3.2),
}
LOWER_IS_WORSE = frozenset(["battery_pct", "battery_volts"])


class TerminalHealth(object):
    def __init__(self, terminal, site=None, vendor=None):
        self.terminal = terminal
        self.site = site
        self.vendor = vendor
        self.punches = 0
        self.rejected = 0
        self.duplicates = 0
        self.missing_seq = 0
        self.drift_worst = 0
        self.reboots = 0
        self.last_seen = None
        self.battery_pct = None
        self.battery_volts = None
        self.notes = []

    def metrics(self, now=None):
        total = self.punches + self.rejected
        out = {
            "reject_pct": 100.0 * self.rejected / total if total else 0.0,
            "duplicate_pct": 100.0 * self.duplicates / self.punches if self.punches else 0.0,
            "missing_seq": self.missing_seq,
            "drift_min": self.drift_worst,
            "reboots": self.reboots,
        }
        if now is not None and self.last_seen is not None:
            out["silent_hours"] = max(0, now - self.last_seen) / 60.0
        if self.battery_pct is not None:
            out["battery_pct"] = self.battery_pct
        if self.battery_volts is not None:
            out["battery_volts"] = self.battery_volts
        return out

    def status(self, now=None):
        """(overall status, list of (metric, value, status) for everything not OK)."""
        worst = STATUS_OK
        bad = []
        for name, value in sorted(self.metrics(now).items()):
            st = grade_metric(name, value)
            if st != STATUS_OK:
                bad.append((name, value, st))
                if _RANK[st] > _RANK[worst]:
                    worst = st
        return worst, bad


def grade_metric(name, value):
    warn, fail = THRESHOLDS[name]
    if name in LOWER_IS_WORSE:
        if value <= fail:
            return STATUS_FAIL
        if value <= warn:
            return STATUS_WARN
        return STATUS_OK
    if value >= fail:
        return STATUS_FAIL
    if value >= warn:
        return STATUS_WARN
    return STATUS_OK


def _get(book, terminal, registry):
    th = book.get(terminal)
    if th is None:
        site = registry.site_of(terminal) if registry is not None else None
        vendor = None
        if registry is not None and registry.known(terminal):
            vendor = registry.get(terminal).vendor
        th = book[terminal] = TerminalHealth(terminal, site, vendor)
    return th


def collect(punches, rejects=None, boots=None, battery=None, gaps=None, drift_worst=None, registry=None):
    """Build {terminal: TerminalHealth}.

    rejects: {terminal: count}; boots: [(terminal, stamp)]; battery: [(terminal, volts or percent)];
    gaps: iterable of replay.GapRange; drift_worst: {terminal: minutes}.
    """
    book = {}
    for p in punches:
        th = _get(book, p.terminal, registry)
        if p.has("DUP"):
            th.duplicates += 1
        th.punches += 1
        if th.last_seen is None or p.stamp > th.last_seen:
            th.last_seen = p.stamp
    for term, n in (rejects or {}).items():
        _get(book, term, registry).rejected += n
    for term, stamp in (boots or []):
        th = _get(book, term, registry)
        th.reboots += 1
        if th.last_seen is None or stamp > th.last_seen:
            th.last_seen = stamp
    for term, reading in (battery or []):
        th = _get(book, term, registry)
        if reading > 100 or isinstance(reading, float) and reading < 10:
            th.battery_volts = reading
        else:
            th.battery_pct = reading
    for gap in (gaps or []):
        _get(book, gap.terminal, registry).missing_seq += gap.size()
    for term, mins in (drift_worst or {}).items():
        _get(book, term, registry).drift_worst = mins
    return book


def silent_terminals(book, registry, day_iso, now):
    """Terminals the registry says were live that day but that never appear in the data."""
    out = []
    for term in registry.active_on(day_iso):
        if term.ident not in book:
            out.append(term.ident)
    return out


def render(book, now=None, registry=None, title="Terminal health"):
    """Plain text report, worst terminals first."""
    rows = []
    for th in book.values():
        status, bad = th.status(now)
        rows.append((-_RANK[status], th.terminal, th, status, bad))
    rows.sort(key=lambda r: (r[0], r[1]))
    lines = [title, "=" * len(title)]
    counts = dict((s, 0) for s in _RANK)
    for _neg, _t, _th, status, _bad in rows:
        counts[status] += 1
    lines.append("%d terminals: %d FAIL, %d WARN, %d OK" % (len(rows), counts[STATUS_FAIL],
                                                           counts[STATUS_WARN], counts[STATUS_OK]))
    lines.append("")
    for _neg, term, th, status, bad in rows:
        where = sites.site_name(th.site) if th.site else "unknown site"
        seen = format_stamp(th.last_seen) if th.last_seen is not None else "never"
        lines.append("%-10s %-4s %-26s punches=%-4d last=%s" % (term, status, where, th.punches, seen))
        for name, value, st in bad:
            lines.append("    %s: %s = %s" % (st, name, _fmt(value)))
        for note in th.notes:
            lines.append("    note: %s" % note)
    return "\n".join(lines)


def _fmt(value):
    if isinstance(value, float):
        return "%.1f" % value
    return str(value)


def csv_rows(book, now=None):
    """Rows (list of lists) for the facilities spreadsheet; header first."""
    rows = [["terminal", "site", "status", "punches", "rejected", "duplicates", "missing_seq", "drift_min",
             "reboots", "last_seen"]]
    for term in sorted(book):
        th = book[term]
        status, _bad = th.status(now)
        rows.append([term, th.site or "", status, th.punches, th.rejected, th.duplicates, th.missing_seq,
                     th.drift_worst, th.reboots, "" if th.last_seen is None else format_stamp(th.last_seen)])
    return rows


def compare_days(today, yesterday):
    """Terminals whose status changed between two runs: [(terminal, before, after)], worst first."""
    out = []
    for term in sorted(set(today) | set(yesterday)):
        now = today[term].status()[0] if term in today else None
        before = yesterday[term].status()[0] if term in yesterday else None
        if now != before:
            out.append((term, before, now))
    out.sort(key=lambda t: (-_RANK.get(t[2], -1), t[0]))
    return out


def visit_list(book, now=None):
    """Terminals facilities should go and look at, FAIL first, then WARN with a battery or drift problem."""
    out = []
    for term in sorted(book):
        status, bad = book[term].status(now)
        names = set(b[0] for b in bad)
        if status == STATUS_FAIL:
            out.append((0, term))
        elif status == STATUS_WARN and names & set(["battery_pct", "battery_volts", "drift_min"]):
            out.append((1, term))
    return [t for _rank, t in sorted(out)]


def site_rollup(book):
    """{site: worst status among its terminals}"""
    out = {}
    for th in book.values():
        st = th.status()[0]
        site = th.site or "?"
        if site not in out or _RANK[st] > _RANK[out[site]]:
            out[site] = st
    return out
