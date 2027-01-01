"""Month-end run for SSP: read the feeds, assess everyone, post to the ledger, write the pack.

    run_month_end(paths, as_of, out_dir)     reads files, writes a report pack and the forms
    run_from_text(feeds_text, as_of)         same work on lines already in memory, writes nothing

main() takes plain strings so the clerk can call it from the old job wrapper:
    main(["absence.csv", "hire.csv", "paydays.csv", "patterns.csv", "fitnotes.csv", "2016-12-31", "outdir"])
"""

from paysuite.ssp import accruals, casework, checks, forms, incapacity, ledger as ledger_mod, reports
from paysuite.ssp.dayutil import parse_day, fmt_day
from paysuite.ssp.loader import Feeds, read_file
from paysuite.ssp.patterns import PatternSource


class RunResult(object):
    def __init__(self):
        self.feeds = None
        self.cases = []
        self.ledger = None
        self.findings = []
        self.spells = {}
        self.accruals = []
        self.forms = []
        self.pack = None

    def summary_lines(self):
        out = reports.summary_block(self.cases)
        sev = checks.count_by_severity(self.findings)
        out.append("Load errors: %d" % len(self.feeds.errors))
        out.append("Checks: %d error, %d warning, %d info" % (sev[checks.SEV_ERROR], sev[checks.SEV_WARN],
                                                              sev[checks.SEV_INFO]))
        out.append("Forms due: %d" % len(self.forms))
        return out


def run_from_text(absence, hire, paydays, pats, notes, as_of, shifts_by_emp=None):
    res = RunResult()
    feeds = Feeds().load_text(absence, hire, paydays, pats, notes)
    res.feeds = feeds
    res.cases = casework.assess_all(feeds, as_of, shifts_by_emp)
    res.spells = incapacity.build_spells(feeds.absences, as_of)
    res.ledger = ledger_mod.Ledger()
    for c in res.cases:
        ledger_mod.post_case(res.ledger, c, as_of)
    src = PatternSource(feeds.patterns, shifts_by_emp)
    res.findings = checks.run_all(feeds, res.cases, res.spells, src, as_of)
    period_first = ledger_mod.period_start(as_of)
    res.accruals = accruals.accrue(res.cases, res.ledger, feeds.hires, period_first + 13)
    nums = forms.FormNumbers()
    year = int(fmt_day(as_of)[:4])
    for case, reason in casework.cases_needing_forms(res.cases):
        prefix = "SSP1"
        serial = nums.take(prefix, year)
        if reason == "LEAVER":
            res.forms.append(forms.render_leaver(case, serial, as_of))
        else:
            res.forms.append(forms.render_ssp1(case, serial, as_of, reason))
    res.pack = reports.month_end_pack(res.cases, res.ledger, src, res.spells, as_of, period_first)
    res.pack.add(accruals.accrual_report(res.accruals, period_first + 13))
    res.pack.add(["DATA CHECKS"] + checks.finding_lines(res.findings))
    return res


def run_month_end(paths, as_of, out_dir):
    """paths: dict with keys absence, hire, paydays, patterns, fitnotes (any may be missing)."""
    def grab(key):
        p = paths.get(key)
        if not p:
            return ()
        return read_file(p)

    res = run_from_text(grab("absence"), grab("hire"), grab("paydays"), grab("patterns"),
                        grab("fitnotes"), as_of)
    res.pack.save(out_dir.rstrip("/") + "/ssp_month_end.txt")
    if res.forms:
        forms.write_forms(out_dir.rstrip("/") + "/ssp_forms.txt", res.forms)
    return res


def main(argv):
    if len(argv) != 7:
        print("usage: absence hire paydays patterns fitnotes as_of out_dir")
        return 2
    as_of = parse_day(argv[5])
    if as_of is None:
        print("bad as-of date %r" % argv[5])
        return 2
    paths = {"absence": argv[0], "hire": argv[1], "paydays": argv[2], "patterns": argv[3],
             "fitnotes": argv[4]}
    res = run_month_end(paths, as_of, argv[6])
    for ln in res.summary_lines():
        print(ln)
    return 0
