"""Budget and establishment tables, and the loader for the text finance sends.

Finance e-mails the budget as plain text once a year with a re-forecast each quarter. Two
layouts have been seen:

    v1 (2016-2020)    SITE;MONTH;POUNDS                   one line per site-month, whole pounds
    v2 (2021-)        kind,key,month,pence[,hours]        kind is SITE, CC or EST (establishment)

``parse_budget_text`` takes either and works out which from the first data line. v1 is kept only
because the 2019 file is still used for the like-for-like column in the annual pack.
"""

from paysuite.tables import cost_centres

# Planning assumptions used when finance has not sent a line for a site (pence per month).
# These were the FY2025 flat budgets and are rounded; they are a fallback, not a target.
FALLBACK_SITE_BUDGET = {
    "MAN1": 6200000,
    "MAN2": 4100000,
    "BHM2": 5300000,
    "LDS1": 3900000,
    "GLA1": 3400000,
    "BRS3": 3000000,
    "NCL1": 2800000,
    "LON1": 7400000,
    "LON2": 6100000,
    "LHR": 8800000,
}

# Establishment: planned full-time-equivalent heads by site (direct staff only).
FALLBACK_ESTABLISHMENT = {
    "MAN1": 42, "MAN2": 28, "BHM2": 36, "LDS1": 26, "GLA1": 23,
    "BRS3": 20, "NCL1": 19, "LON1": 44, "LON2": 37, "LHR": 49,
}

# Planned overtime share of paid hours, percent. One number for the whole firm until 2023,
# per-site since. Sites not listed use DEFAULT_OT_PLAN.
DEFAULT_OT_PLAN = 8
OT_PLAN_BY_SITE = {
    "LHR": 11,
    "LON1": 9,
    "NCL1": 6,
}

# Agency ceiling as a share of total labour cost, percent (board paper, 2024).
AGENCY_CEILING_PCT = 15


class BudgetError(Exception):
    pass


class Budget(object):
    """Budget lines in pence by (kind, key, month). month '*' means every month."""

    def __init__(self, source="fallback"):
        self.source = source
        self._site = {}
        self._cc = {}
        self._est = {}
        self._hours = {}

    # -- loading -------------------------------------------------------
    def put(self, kind, key, month, pence, hours=None):
        table = {"SITE": self._site, "CC": self._cc, "EST": self._est}.get(kind)
        if table is None:
            raise BudgetError("unknown budget kind %r" % kind)
        table[(key, month)] = pence
        if hours is not None:
            self._hours[(kind, key, month)] = hours

    # -- lookups -------------------------------------------------------
    def site(self, site, month):
        for m in (month, "*"):
            if (site, m) in self._site:
                return self._site[(site, m)]
        return FALLBACK_SITE_BUDGET.get(site, 0)

    def cc(self, code, month):
        for m in (month, "*"):
            if (code, m) in self._cc:
                return self._cc[(code, m)]
        return None

    def establishment(self, site, month="*"):
        for m in (month, "*"):
            if (site, m) in self._est:
                return self._est[(site, m)]
        return FALLBACK_ESTABLISHMENT.get(site, 0)

    def hours(self, kind, key, month):
        return self._hours.get((kind, key, month)) or self._hours.get((kind, key, "*"))

    def known_sites(self):
        names = set(FALLBACK_SITE_BUDGET)
        names.update(k for k, _m in self._site)
        return sorted(names)

    def total_for_month(self, month, sites=None):
        total = 0
        for s in (sites or self.known_sites()):
            total += self.site(s, month)
        return total


def default_budget():
    return Budget()


def _first_data_line(lines):
    for raw in lines:
        text = raw.strip()
        if text and not text.startswith("#"):
            return text
    return ""


def parse_budget_text(text):
    """Budget from the e-mailed text. Raises BudgetError naming the line on bad input."""
    lines = text.splitlines()
    first = _first_data_line(lines)
    budget = Budget(source="file")
    if not first:
        return budget
    v1 = ";" in first
    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(";" if v1 else ",")]
        try:
            if v1:
                site, month, pounds = parts[0], parts[1], int(parts[2])
                budget.put("SITE", site.upper(), month, pounds * 100)
            else:
                kind = parts[0].upper()
                hours = int(parts[4]) if len(parts) > 4 and parts[4] else None
                budget.put(kind, parts[1].upper(), parts[2], int(parts[3]), hours)
        except (IndexError, ValueError):
            raise BudgetError("line %d: cannot read %r" % (n, raw.strip()))
    return budget


def load_budget_v1(text):
    """Deprecated: use parse_budget_text. Kept for the annual pack's 2019 comparison."""
    if ";" not in text:
        raise BudgetError("not a v1 budget file")
    return parse_budget_text(text)


def read_budget_file(path):
    with open(path, "r") as handle:
        return parse_budget_text(handle.read())


def ot_plan_percent(site):
    return OT_PLAN_BY_SITE.get(site, DEFAULT_OT_PLAN)


def cc_group(code):
    """Coarse family for a cost centre, by the first digit (finance's reporting tree)."""
    if not code or not cost_centres.is_valid(code):
        return "UNMAPPED"
    return {
        "1": "INBOUND/OUTBOUND",
        "2": "PICK/PACK",
        "3": "ENGINEERING",
        "4": "ENGINEERING",
        "5": "CUSTOMER",
        "6": "SOUTH OPS",
        "7": "SPECIALIST",
        "8": "SUPPORT",
        "9": "SUPPORT",
    }.get(code[0], "UNMAPPED")


# TODO: the board want the budget split by shift pattern; nobody has said where that data lives.
