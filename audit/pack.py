"""Putting the audit pack together at period close and at year end.

``close_period`` is what the controller's job calls once the run has been approved: it checks that
the controls are done, compares with the previous run, seals the archive, pins the trail and writes
the paper report. ``year_end`` does the heavier cross-checks for the external audit.

Everything the job needs is passed in; there is no global state. The result of both is a ``Packet``.
"""

from collections import namedtuple

from paysuite.audit import controls, extract, recon, reportfmt, runcompare, sod
from paysuite.audit.constants import EV_RUN_CLOSE, SEV_FAIL
from paysuite.audit.trail import append, summary_lines, verify

Packet = namedtuple("Packet", "period verdict lines findings trail")


def _close_findings(register, period, old_run, new_run):
    found = []
    ok, blockers = controls.can_close_run(register, period)
    if not ok:
        for ident in blockers:
            found.append(runcompare.Finding(SEV_FAIL, "control-open", ident,
                                            "blocking control not done"))
    found.extend(runcompare.compare(old_run, new_run))
    return found


def close_period(trail, register, period, stamp, actor, old_run, new_run, archive=None):
    """Run the closing checks. Closes the run in the trail only when nothing fails."""
    found = _close_findings(register, period, old_run, new_run)
    verdict = runcompare.verdict(found)
    sod_found = sod.check_run(trail, period)
    found.extend(runcompare.Finding(f.severity, f.rule, f.who, f.text) for f in sod_found)
    verdict = runcompare.verdict(found)
    if verdict != "stop":
        trail = append(trail, stamp, actor, EV_RUN_CLOSE, "run:%s" % period,
                       "verdict %s, %d findings" % (verdict, len(found)))
        if archive is not None and not archive.is_sealed(period):
            if archive.periods().count(period):
                archive.set_clock(stamp)
                archive.seal(period, actor)
                trail = archive.trail if archive.trail is not None else trail
    lines = []
    lines.extend(reportfmt.title_block("Period close", period, stamp))
    lines.extend(reportfmt.banner(verdict))
    lines.extend(reportfmt.heading("Run comparison"))
    lines.extend(reportfmt.run_summary_block(runcompare.summary_table(old_run, new_run)))
    lines.extend(reportfmt.heading("Findings"))
    lines.extend(reportfmt.findings_block(found))
    lines.extend(reportfmt.signature_block(["Controller", "Approver"]))
    return Packet(period, verdict, lines, found, trail)


def year_end(trail, ledger, log, rows, sealed_periods, stamp):
    """Cross-checks for the external audit: chain, segregation, record agreement."""
    problems = verify(trail)
    review = sod.full_review(trail, stamp)
    gaps = recon.everything(rows, ledger, log, trail, sealed_periods)
    lines = []
    lines.extend(reportfmt.title_block("Year end audit review", "-", stamp))
    lines.extend(reportfmt.heading("Trail"))
    lines.extend(summary_lines(trail))
    lines.extend(reportfmt.heading("Segregation of duties"))
    lines.extend(sod.render(review))
    lines.extend(reportfmt.heading("Record agreement"))
    lines.extend(recon.render(gaps))
    worst = "stop" if (problems or any(f.severity >= SEV_FAIL for f in review)) else (
        "review" if gaps or review else "pass")
    found = [runcompare.Finding(f.severity, f.rule, f.who, f.text) for f in review]
    return Packet("year", worst, lines, found, trail)


def pack_files(run, ledger, log, trail, folder, period):
    """Write the CSV pack for a period and return {name: digest}."""
    return extract.write_pack(folder, extract.build_pack(run, ledger, log, trail), period)
