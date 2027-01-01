"""Name to report lookup, and the month end run.

The helpdesk asks for reports by short name ('pack', 'otsg', ...); the month end checklist runs a
fixed list of them into a folder. Everything is registered in ``REPORTS`` as a ``Spec`` so there
is one place to see what exists.

Every report function takes the staff list (``list of EmployeePay``) plus keyword options and
returns text. ``write_run`` is the only thing in this module that touches the file system and
only when it is called.
"""

from paysuite.reporting import (agency_usage, bi_csv, bi_xml, budgets, cc_drill, compliance,
                                headcount, kpi_text, legacy_reports, mgmt_pack, overtime_analysis,
                                premium_analysis, variance, weekly_digest)


class Spec(object):
    __slots__ = ("name", "title", "func", "since", "kind", "needs_budget")

    def __init__(self, name, title, func, since, kind="text", needs_budget=False):
        self.name = name
        self.title = title
        self.func = func
        self.since = since
        self.kind = kind          # text | csv | xml
        self.needs_budget = needs_budget


def _kpi(staff, **kw):
    return "\n".join(kpi_text.dashboard(staff)) + "\n"


def _legacy(staff, **kw):
    return legacy_reports.full_report(staff) + "\n"


def _csv(staff, **kw):
    return bi_csv.drop_text(staff)


def _xml(staff, **kw):
    return bi_xml.xml_text_for(staff, include_cc=kw.get("include_cc", False))


def _digest(staff, **kw):
    return weekly_digest.weekly_digest(staff)


def _pack(staff, budget=None, ym=None, **kw):
    return mgmt_pack.ManagementPack(ym, budget).render(staff)


def _variance(staff, budget=None, **kw):
    return variance.variance_report(staff, budget)


def _ot(staff, **kw):
    return overtime_analysis.overtime_analysis(staff, kw.get("include_agency", True))


def _agency(staff, **kw):
    return agency_usage.agency_pack(staff)


def _comp(staff, **kw):
    return compliance.compliance_summary(staff)


def _headcount(staff, budget=None, **kw):
    return headcount.headcount_report(staff, budget)


def _premium(staff, **kw):
    return premium_analysis.premium_report(staff)


def _drill(staff, **kw):
    return cc_drill.drill_report(staff, kw.get("depth", 3))


def _patterns(staff, **kw):
    return weekly_digest.pattern_report(staff)


_SPECS = [
    Spec("pack", "Monthly management pack", _pack, 2018, needs_budget=True),
    Spec("otsg", "Overtime by site and grade", _ot, 2019),
    Spec("var", "Labour cost variance", _variance, 2021, needs_budget=True),
    Spec("agency", "Agency usage and conversion", _agency, 2022),
    Spec("comp", "Night work and working time", _comp, 2020),
    Spec("hc", "Headcount", _headcount, 2018, needs_budget=True),
    Spec("kpi", "KPI board", _kpi, 2022),
    Spec("week", "Weekly digest", _digest, 2023),
    Spec("prem", "Pay elements and gross to net", _premium, 2024),
    Spec("cc", "Cost centre drill-down", _drill, 2024),
    Spec("shifts", "Shift patterns", _patterns, 2025),
    Spec("legacy", "Legacy function reports", _legacy, 2016),
    Spec("bicsv", "BI csv drop", _csv, 2019, kind="csv"),
    Spec("bixml", "BI xml feed", _xml, 2022, kind="xml"),
]

REPORTS = dict((s.name, s) for s in _SPECS)

# short names the old checklist used
ALIASES = {
    "monthly": "pack",
    "overtime": "otsg",
    "variance": "var",
    "agy": "agency",
    "night": "comp",
    "headcount": "hc",
    "kpis": "kpi",
    "weekly": "week",
    "csv": "bicsv",
    "xml": "bixml",
}

MONTH_END = ("pack", "otsg", "var", "agency", "comp", "hc", "kpi", "bicsv", "bixml")

SUFFIX = {"text": ".txt", "csv": ".csv", "xml": ".xml"}


class UnknownReport(KeyError):
    pass


def lookup(name):
    key = ALIASES.get(name.lower(), name.lower())
    try:
        return REPORTS[key]
    except KeyError:
        raise UnknownReport("no management report called %r (try: %s)" % (name, ", ".join(sorted(REPORTS))))


def names():
    return sorted(REPORTS)


def listing():
    """Lines for the 'reports' help screen."""
    out = ["%-8s %-34s %5s" % ("NAME", "TITLE", "SINCE")]
    for spec in sorted(_SPECS, key=lambda s: (s.since, s.name)):
        out.append("%-8s %-34s %5d" % (spec.name, spec.title, spec.since))
    return out


def run(name, staff, budget=None, **options):
    spec = lookup(name)
    if spec.needs_budget:
        options["budget"] = budget
    return spec.func(staff, **options)


def run_many(staff, which=MONTH_END, budget=None):
    """List of (name, text) for the given names, in order. Failures are reported inline so one
    broken report does not lose the rest of the run."""
    out = []
    for name in which:
        try:
            out.append((name, run(name, staff, budget)))
        except Exception as exc:     # noqa -- month end must finish
            out.append((name, "REPORT FAILED: %s: %s\n" % (type(exc).__name__, exc)))
    return out


def write_run(folder, staff, which=MONTH_END, budget=None, stem="mgmt"):
    """Write each report to folder/<stem>_<name><suffix>. Returns the list of paths written."""
    import os
    paths = []
    for name, text in run_many(staff, which, budget):
        spec = lookup(name)
        path = os.path.join(folder, "%s_%s%s" % (stem, spec.name, SUFFIX[spec.kind]))
        newline = "" if spec.kind == "csv" else "\n"
        with open(path, "w", encoding="utf-8", newline=newline) as handle:
            handle.write(text)
        paths.append(path)
    return paths


def load_budget(path=None):
    if not path:
        return budgets.default_budget()
    return budgets.read_budget_file(path)


def run_checks(staff):
    """Self checks of the two exports; a list of problem strings, empty when fine."""
    return bi_csv.self_check(staff) + bi_xml.self_check(staff)
