"""Cross checks between the audit records themselves.

The trail, the archive index, the sign-off ledger and the change log are kept by different hands and
should tell one story. These functions look for the places where they do not:

* archived reports with no trail record (and trail records for reports that are not there);
* sign-offs that have no trail record, or whose trail record disagrees;
* changes in the log that the trail does not carry;
* runs closed in the trail without a sealed archive period.

Each returns a list of ``Gap`` tuples. An empty list is the good answer.
"""

from collections import namedtuple

from paysuite.audit import changelog, signoff
from paysuite.audit.constants import (
    EV_REPORT_ARCHIVED, EV_REPORT_PURGED, EV_RUN_CLOSE, EV_SIGNOFF, EV_SIGNOFF_VOID,
)
from paysuite.audit.trail import select

Gap = namedtuple("Gap", "area ref text")

A_ARCHIVE = "archive"
A_SIGNOFF = "signoff"
A_CHANGE = "change"
A_RUN = "run"


def _archived_subjects(trail):
    """{subject: last event kind} for archive-related trail records that name a file."""
    out = {}
    for rec in trail.records:
        if rec.kind in (EV_REPORT_ARCHIVED, EV_REPORT_PURGED) and rec.subject.count("/") == 2:
            if rec.kind == EV_REPORT_ARCHIVED and rec.detail.startswith("hold"):
                continue
            out[rec.subject] = rec.kind
    return out


def archive_vs_trail(rows, trail):
    """``rows`` are archive IndexRow tuples."""
    gaps = []
    seen = _archived_subjects(trail)
    present = set()
    for row in rows:
        subject = "%s/%s/%s" % (row.period, row.kind, row.name)
        present.add(subject)
        if seen.get(subject) != EV_REPORT_ARCHIVED:
            gaps.append(Gap(A_ARCHIVE, subject, "stored but the trail does not say so"))
    for subject, kind in sorted(seen.items()):
        if kind == EV_REPORT_ARCHIVED and subject not in present:
            gaps.append(Gap(A_ARCHIVE, subject, "trail says stored; not in the index"))
    return gaps


def signoffs_vs_trail(ledger, trail):
    gaps = []
    recorded = {}
    for rec in select(trail, kind=EV_SIGNOFF):
        # subject is run:<run>/<ident>
        ident = rec.subject.rsplit("/", 1)[-1]
        recorded[ident] = rec
    voided = set()
    for rec in select(trail, kind=EV_SIGNOFF_VOID):
        voided.add(rec.subject.rsplit("/", 1)[-1])
    for s in ledger:
        if s.voids:
            if s.voids not in voided:
                gaps.append(Gap(A_SIGNOFF, s.ident, "void of %s is not in the trail" % s.voids))
            continue
        rec = recorded.get(s.ident)
        if rec is None:
            gaps.append(Gap(A_SIGNOFF, s.ident, "not in the trail"))
            continue
        if rec.actor != s.actor:
            gaps.append(Gap(A_SIGNOFF, s.ident, "trail actor %s, ledger actor %s" % (rec.actor, s.actor)))
        if rec.stamp != s.stamp:
            gaps.append(Gap(A_SIGNOFF, s.ident, "trail stamp %s, ledger stamp %s" % (rec.stamp,
                                                                                    s.stamp)))
    known = set(s.ident for s in ledger)
    for ident in sorted(recorded):
        if ident not in known:
            gaps.append(Gap(A_SIGNOFF, ident, "in the trail but not in the ledger"))
    return gaps


def changes_vs_trail(log, trail):
    gaps = []
    carried = changelog.from_trail(trail)
    keys = set((c.stamp, c.table, c.key, c.old, c.new) for c in carried)
    for c in log:
        if (c.stamp, c.table, c.key, c.old, c.new) not in keys:
            gaps.append(Gap(A_CHANGE, "%s:%s" % (c.table, c.key), "change at %s is not in the trail" % (
                c.stamp)))
    logged = set((c.stamp, c.table, c.key, c.old, c.new) for c in log)
    for c in carried:
        if (c.stamp, c.table, c.key, c.old, c.new) not in logged:
            gaps.append(Gap(A_CHANGE, "%s:%s" % (c.table, c.key), "trail has a change the log lacks"))
    return gaps


def closed_runs(trail):
    """Run identifiers with a close record."""
    out = []
    for rec in select(trail, kind=EV_RUN_CLOSE):
        if rec.subject.startswith("run:"):
            ident = rec.subject[4:].split("/")[0].split(":")[0]
            if ident not in out:
                out.append(ident)
    return out


def runs_vs_seals(trail, sealed_periods):
    """A closed run should have a sealed archive period of the same name."""
    gaps = []
    for run in closed_runs(trail):
        if run not in sealed_periods:
            gaps.append(Gap(A_RUN, run, "closed but its archive period is not sealed"))
    return gaps


def signoffs_for_closed_runs(ledger, trail, expected):
    """``expected`` is {run: [signoff.Exc, ...]}: exceptions each closed run raised. Every one must be
    covered by live sign-offs."""
    gaps = []
    for run in closed_runs(trail):
        for exc in signoff.uncovered(ledger, expected.get(run, [])):
            gaps.append(Gap(A_RUN, run, "closed with %s for %s not signed off" % (
                exc.code, exc.employee or "-")))
    return gaps


def everything(rows, ledger, log, trail, sealed_periods, expected=None):
    gaps = []
    gaps.extend(archive_vs_trail(rows, trail))
    gaps.extend(signoffs_vs_trail(ledger, trail))
    gaps.extend(changes_vs_trail(log, trail))
    gaps.extend(runs_vs_seals(trail, sealed_periods))
    if expected is not None:
        gaps.extend(signoffs_for_closed_runs(ledger, trail, expected))
    gaps.sort(key=lambda g: (g.area, g.ref, g.text))
    return gaps


def render(gaps):
    if not gaps:
        return ["records agree"]
    return ["%-8s %-34s %s" % (g.area, g.ref, g.text) for g in gaps]


def count_by_area(gaps):
    out = {}
    for g in gaps:
        out[g.area] = out.get(g.area, 0) + 1
    return out
