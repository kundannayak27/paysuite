"""Text reports of a run, for the payroll clerks' morning pile.

Also holds the sanity checks on the export lines and the audit trail of changes.

All of these return lists of lines; printing or filing them is up to the caller.
"""

from paysuite.core.dates import day_text, parse_stamp, week_commencing
from paysuite.timeclock import health
from paysuite.timeclock.base import format_stamp
from paysuite.timeclock.pairing import unresolved_report
from paysuite.timeclock.punch import (F_DRIFT, F_DUPLICATE, F_LATE, F_OVERRIDE, F_QUIRK, F_SUPERVISOR, F_UTC,
                                      KIND_LABEL)


# Sanity checks on the export before it goes to pay.
# Sanity checks on the export before it goes to pay.
# These do not stop anything; they make a list for the payroll clerks. The rules mirror the standard
# (rest between shifts, consecutive days, long shifts, early starts) but are restated here in terms of the
# export lines, so they are cheap to run on a file without the pay engine.


REST_MIN = 11 * 60          # clause 9: daily rest
LONG_SHIFT = 12 * 60
SEVENTH = 7
WEEK_WARN = 48 * 60
EARLY_FROM = 4 * 60
EARLY_TO = 5 * 60 + 30
NIGHT_START = 22 * 60
NIGHT_END = 6 * 60

SEV_INFO = "info"
SEV_WARN = "warn"
SEV_HIGH = "high"


class Finding(object):
    __slots__ = ("code", "severity", "employee", "text", "shift_id")

    def __init__(self, code, severity, employee, text, shift_id=None):
        self.code = code
        self.severity = severity
        self.employee = employee
        self.text = text
        self.shift_id = shift_id

    def __repr__(self):
        return "Finding(%s %s %s)" % (self.code, self.employee, self.shift_id)

    def line(self):
        return "%-5s %-9s %s %s" % (self.severity, self.code, self.employee, self.text)


class Row(object):
    """Export line with its times worked out once."""

    def __init__(self, line):
        self.line = line
        self.start = parse_stamp(line.clock_in)
        self.end = parse_stamp(line.clock_out)
        self.day = self.start // 1440 if self.start is not None else None

    @property
    def elapsed(self):
        return self.end - self.start


def rows_for(lines):
    by_emp = {}
    for ln in lines:
        row = Row(ln)
        if row.start is None or row.end is None:
            continue
        by_emp.setdefault(ln.employee, []).append(row)
    for lst in by_emp.values():
        lst.sort(key=lambda r: r.start)
    return by_emp


def _minutes_into_day(stamp):
    return stamp % 1440


def check_rest(rows):
    found = []
    for a, b in zip(rows, rows[1:]):
        gap = b.start - a.end
        if gap < REST_MIN:
            found.append(Finding("REST", SEV_WARN, a.line.employee,
                                 "only %d min between %s and %s" % (gap, a.line.clock_out, b.line.clock_in),
                                 b.line.shift_id))
    return found


def check_consecutive(rows):
    """Run of days worked without a break of a whole day; flags the seventh and each after it."""
    found = []
    run = 0
    last_day = None
    for r in rows:
        if r.day == last_day:
            continue
        if last_day is not None and r.day == last_day + 1:
            run += 1
        else:
            run = 1
        last_day = r.day
        if run >= SEVENTH:
            found.append(Finding("CONSEC", SEV_HIGH, r.line.employee,
                                 "day %d in a row on %s" % (run, day_text(r.day)), r.line.shift_id))
    return found


def check_lengths(rows):
    found = []
    for r in rows:
        if r.elapsed > LONG_SHIFT:
            found.append(Finding("LONG", SEV_WARN, r.line.employee,
                                 "%d h %02d min on %s" % (r.elapsed // 60, r.elapsed % 60, day_text(r.day)),
                                 r.line.shift_id))
        if r.elapsed > 360 and r.line.break_min < 30:
            found.append(Finding("BREAK", SEV_INFO, r.line.employee,
                                 "break %d min on a %d h shift" % (r.line.break_min, r.elapsed // 60),
                                 r.line.shift_id))
        if r.line.break_source == "auto":
            found.append(Finding("AUTOBRK", SEV_INFO, r.line.employee, "break deducted automatically",
                                 r.line.shift_id))
    return found


def check_week(rows):
    found = []
    totals = {}
    for r in rows:
        wk = week_commencing(r.day)
        totals[wk] = totals.get(wk, 0) + r.elapsed - r.line.break_min
    for wk in sorted(totals):
        if totals[wk] > WEEK_WARN:
            found.append(Finding("WEEK", SEV_WARN, rows[0].line.employee,
                                 "%d h %02d min worked in the week from %s" % (
                                     totals[wk] // 60, totals[wk] % 60, day_text(wk))))
    return found


def check_start_windows(rows):
    found = []
    for r in rows:
        mod = _minutes_into_day(r.start)
        if EARLY_FROM <= mod <= EARLY_TO:
            found.append(Finding("EARLY", SEV_INFO, r.line.employee,
                                 "early start at %s" % r.line.clock_in[11:], r.line.shift_id))
        if mod >= NIGHT_START or mod < NIGHT_END:
            found.append(Finding("NIGHT", SEV_INFO, r.line.employee,
                                 "night start at %s" % r.line.clock_in[11:], r.line.shift_id))
    return found


def check_estimates(rows):
    return [Finding("ESTIMATE", SEV_WARN, r.line.employee, "clock time was estimated", r.line.shift_id)
            for r in rows if r.line.estimated]


CHECKS = [check_rest, check_consecutive, check_lengths, check_week, check_start_windows, check_estimates]


def run_checks(lines, skip=()):
    """All findings for a list of ExportLine, ordered by employee then severity."""
    out = []
    for emp, rows in sorted(rows_for(lines).items()):
        for fn in CHECKS:
            if fn.__name__ in skip:
                continue
            out.extend(fn(rows))
    order = {SEV_HIGH: 0, SEV_WARN: 1, SEV_INFO: 2}
    out.sort(key=lambda f: (f.employee, order[f.severity], f.code))
    return out


def overlap_between_employees(lines):
    """(a, b) export lines for different employees that share a shift id. Should never happen."""
    seen = {}
    clash = []
    for ln in lines:
        other = seen.get(ln.shift_id)
        if other is not None:
            clash.append((other, ln))
        else:
            seen[ln.shift_id] = ln
    return clash


def finding_counts(findings):
    out = {}
    for f in findings:
        out[f.code] = out.get(f.code, 0) + 1
    return out


# Audit trail: everything we changed between what a terminal said and what goes to pay.
# Internal audit asked for this in 2023 after a disputed clock-out at LHR. For every punch that was moved,
# repaired, converted or made up we keep one line saying what, by how much and why.


REASONS = {
    F_DRIFT: "clock drift correction",
    F_QUIRK: "firmware repair",
    F_UTC: "converted from UTC",
    F_OVERRIDE: "supervisor override",
    F_DUPLICATE: "double tap ignored",
    F_LATE: "arrived late",
    F_SUPERVISOR: "keyed in by a supervisor",
}

# these flags only describe a punch; they never change what it says
INFORMATION_ONLY = frozenset([F_LATE, F_SUPERVISOR])


class Entry(object):
    __slots__ = ("employee", "terminal", "what", "before", "after", "reasons")

    def __init__(self, employee, terminal, what, before, after, reasons):
        self.employee = employee
        self.terminal = terminal
        self.what = what
        self.before = before
        self.after = after
        self.reasons = reasons

    def delta(self):
        if self.before is None or self.after is None:
            return None
        return self.after - self.before

    def text(self):
        d = self.delta()
        change = "" if not d else " (%+d min)" % d
        b = "-" if self.before is None else format_stamp(self.before)
        a = "-" if self.after is None else format_stamp(self.after)
        return "%s %s %s: %s -> %s%s [%s]" % (self.employee, self.terminal, self.what, b, a, change,
                                              ", ".join(self.reasons))


def entries_for_punches(punches):
    out = []
    for p in punches:
        reasons = [REASONS[f] for f in sorted(p.flags) if f in REASONS]
        if not reasons:
            continue
        if p.flags <= INFORMATION_ONLY and p.stamp == p.raw_stamp:
            continue
        out.append(Entry(p.employee, p.terminal, p.kind, p.raw_stamp, p.stamp, reasons))
    return out


def entries_for_pairs(pairs):
    out = []
    for pr in pairs:
        if "EST_OUT" in pr.flags:
            out.append(Entry(pr.employee, pr.terminal, "OUT", None, pr.out_stamp, ["estimated clock-out"]))
        if "EST_IN" in pr.flags:
            out.append(Entry(pr.employee, pr.terminal, "IN", None, pr.in_stamp, ["estimated clock-in"]))
        if pr.break_override is not None:
            out.append(Entry(pr.employee, pr.terminal, "BREAK", None, None,
                             ["break set by supervisor to %d min" % pr.break_override]))
    return out


def audit_entries(punches, pairs):
    entries = entries_for_punches(punches) + entries_for_pairs(pairs)
    entries.sort(key=lambda e: (e.employee, e.after if e.after is not None else 0, e.what))
    return entries


def audit_tally(entries):
    """{reason: count}"""
    counts = {}
    for e in entries:
        for r in e.reasons:
            counts[r] = counts.get(r, 0) + 1
    return counts


def render_audit(entries):
    lines = [e.text() for e in entries]
    counts = audit_tally(entries)
    lines.append("")
    for reason in sorted(counts):
        lines.append("%4d  %s" % (counts[reason], reason))
    return "\n".join(lines)


def punch_listing(punches, employee=None):
    """One line per punch, in time order."""
    out = []
    for p in sorted(punches, key=lambda q: q.sort_key()):
        if employee is not None and p.employee != employee:
            continue
        flags = ",".join(sorted(p.flags))
        out.append("%s  %-9s %-6s %-12s %s" % (format_stamp(p.stamp), p.terminal, p.employee,
                                              KIND_LABEL.get(p.kind, p.kind), flags))
    return out


def shift_listing(pairs):
    out = []
    for pr in pairs:
        a = "--" if pr.in_stamp is None else format_stamp(pr.in_stamp)
        b = "--" if pr.out_stamp is None else format_stamp(pr.out_stamp)
        mark = "*" if pr.flags & set(["EST_IN", "EST_OUT"]) else " "
        out.append("%-6s %s -> %s%s brk=%-3d %s" % (pr.employee, a, b, mark, pr.break_minutes(),
                                                    pr.site or "?"))
    return out


def exceptions_page(result):
    """Everything a clerk must look at, most urgent first."""
    lines = ["EXCEPTIONS", "----------"]
    pending = unresolved_report(result.exceptions)
    lines.append("Shifts that could not be completed: %d" % len(pending))
    lines.extend("  " + ln for ln in pending)
    lines.append("Rejected at export: %d" % len(result.export.rejects))
    for emp, when, why in sorted(result.export.rejects):
        lines.append("  %s %s %s" % (emp, when, why))
    refused = [o for o in result.override_outcomes if not o.applied]
    lines.append("Overrides refused: %d" % len(refused))
    for o in refused:
        who = o.override.employee if o.override is not None else "?"
        lines.append("  %s %s" % (who, o.why))
    if result.notes:
        lines.append("Notes:")
        lines.extend("  " + n for n in result.notes)
    return lines


def daily_summary(lines):
    """Per day: how many shifts and how many hours, from export lines."""
    per = {}
    for ln in lines:
        stamp_day = ln.clock_in[:10]
        row = per.setdefault(stamp_day, [0, 0])
        row[0] += 1
        from paysuite.core.dates import parse_stamp
        a, b = parse_stamp(ln.clock_in), parse_stamp(ln.clock_out)
        row[1] += (b - a) - ln.break_min
    return ["%s  %3d shifts  %7.2f h" % (d, per[d][0], per[d][1] / 60.0) for d in sorted(per)]


def full_report(result, now=None):
    """The whole morning pile in one list of lines."""
    out = ["TIMECLOCK RUN", "=============", result.summary(), ""]
    out.extend(exceptions_page(result))
    out.append("")
    out.append("DAILY")
    out.extend(daily_summary(result.export.lines))
    findings = run_checks(result.export.lines)
    out.append("")
    out.append("CHECKS (%d)" % len(findings))
    out.extend(f.line() for f in findings if f.severity != SEV_INFO)
    trail = audit_entries(result.punches, result.pairs)
    out.append("")
    out.append("CHANGES MADE (%d)" % len(trail))
    out.extend(e.text() for e in trail)
    out.append("")
    out.append(health.render(result.health, now))
    return out


def period_header(first_day):
    return "Pay period starting %s" % day_text(first_day)
