"""Cost centre closures, August 2023: 1001 and 5500 are folded into live centres.

Finance closed two cost centres in the 2023 chart of accounts review and told payroll to stop
accepting them (tables.cost_centres.CLOSED). Stored shifts that still carry them have to move to a
live centre so the history costs correctly.

    1001  Inbound goods            -> 1083 (Inbound goods - North) at northern and Scottish sites,
                                      6212 (Inbound goods - South) everywhere else
    5500  Temporary labour         -> the centre the same person is mostly booked to elsewhere in the
                                      data; if there is none, left on 5500 and reported

The region of a site comes from ``tables.sites.SITE_REGIONS``. A site not in the table counts as
south. That is what finance said when asked; it is written down here because the first reaction is
always that it ought to be an error.

Written in the 2023 payroll systems style: configuration at the top as plain dicts, one function
per merge, and a ``MERGES`` list that the runner of this module walks in order.
"""

from collections import Counter

from paysuite.migrations.rowtools import Change, add_column, clean, dump, load, need_columns
from paysuite.tables import cost_centres, sites

NORTH_REGIONS = ("NORTH", "SCOTLAND")
NORTH_TARGET = "1083"
SOUTH_TARGET = "6212"
# TODO: Midlands inbound has no cost centre of its own; BHM2 goes south for now (see ticket PAY-418)

REGION_OVERRIDES = {
    # site -> region, when tables.sites is wrong or silent for it
    "MAN2": "NORTH",
}


def describe():
    return ("Folds closed cost centres into live ones: 1001 -> 1083 (northern and Scottish sites) or "
            "6212 (others); 5500 -> the person's most used other centre in the same data, else left "
            "and reported. Rows already on a live centre are untouched.")


def region_of(site):
    site = clean(site).upper()
    if site in REGION_OVERRIDES:
        return REGION_OVERRIDES[site]
    return sites.SITE_REGIONS.get(site, "")


def merge_1001(row, context):
    """New centre for a row booked to 1001."""
    return NORTH_TARGET if region_of(row.get("site")) in NORTH_REGIONS else SOUTH_TARGET


def merge_5500(row, context):
    """New centre for a row booked to 5500, from the person's other bookings. None if they have none."""
    usual = context["usual"].get(clean(row.get("employee")))
    if usual is None:
        return None
    return usual


MERGES = (
    ("1001", merge_1001),
    ("5500", merge_5500),
)


def build_context(rows):
    """Per employee, the most common live cost centre they are booked to in this data.

    Ties are broken by the lower code, so that two runs over the same data agree.
    """
    seen = {}
    for row in rows:
        who = clean(row.get("employee"))
        cc = clean(row.get("cost_centre"))
        if not who or not cost_centres.is_valid(cc):
            continue
        seen.setdefault(who, Counter())[cc] += 1
    usual = {}
    for who, counter in seen.items():
        best = sorted(counter.items(), key=lambda item: (-item[1], item[0]))
        usual[who] = best[0][0]
    return {"usual": usual}


def _decisions(rows):
    """List of (index, old, new or None, rule) for every row a merge applies to."""
    ctx = build_context(rows)
    out = []
    for index, row in enumerate(rows):
        cc = clean(row.get("cost_centre"))
        for old, fn in MERGES:
            if cc == old:
                out.append((index, old, fn(row, ctx), "merge-" + old))
                break
    return out


def plan(rows):
    header, data, was_text = load(rows)
    need_columns(header, ("employee", "site", "cost_centre"))
    changes = []
    for index, old, new, rule in _decisions(data):
        if new is None:
            changes.append(Change(index + 1, "cost_centre", old, None, "no other bookings for %s"
                                  % clean(data[index].get("employee"))))
        else:
            changes.append(Change(index + 1, "cost_centre", old, new, rule))
    return changes


def apply(rows):
    header, data, was_text = load(rows)
    need_columns(header, ("employee", "site", "cost_centre"))
    for index, old, new, rule in _decisions(data):
        if new is not None:
            data[index]["cost_centre"] = new
    return dump(header, data, was_text)


def unresolved(rows):
    """Row numbers (1-based) still on a closed centre after apply()."""
    header, data, was_text = load(apply(rows))
    return [n + 1 for n, row in enumerate(data) if clean(row.get("cost_centre")) in cost_centres.CLOSED]


def by_target(rows):
    """{new code: rows moved}, for the finance cover note."""
    header, data, was_text = load(rows)
    tally = Counter()
    for index, old, new, rule in _decisions(data):
        if new is not None:
            tally[new] += 1
    return dict(tally)


# Not part of the merge but it was asked for in the same ticket: list the people on 5500 so that HR
# can confirm they are agency. Returns (employee, rows) sorted by employee.
def people_on_5500(rows):
    header, data, was_text = load(rows)
    count = Counter()
    for row in data:
        if clean(row.get("cost_centre")) == "5500":
            count[clean(row.get("employee"))] += 1
    return sorted(count.items())


# Old version of the 5500 rule, from the first draft: move everyone to 7842 (Seasonal peak pool).
# Rejected by finance because it put agency labour into the peak pool budget. Left here so the
# reason it is not used is findable.
def _merge_5500_first_draft(row, context):
    return "7842"


# ---------------------------------------------------------------------------------------------------
# Checks for the finance sign-off. Added by AK in September 2023.

def closed_in_use(rows):
    """{closed code: rows} before the merge, for every code in tables.cost_centres.CLOSED."""
    header, data, was_text = load(rows)
    tally = Counter()
    for row in data:
        cc = clean(row.get("cost_centre"))
        if cc in cost_centres.CLOSED:
            tally[cc] += 1
    return dict(tally)


def other_closed(rows):
    """Closed codes present that this migration does NOT handle (3399 is the 2024 one). Reported so
    that nobody thinks the merge cleans the file completely."""
    handled = set(code for code, fn in MERGES)
    return sorted(code for code in closed_in_use(rows) if code not in handled)


def regions_seen(rows):
    """{region: rows on 1001} -- how the 1001 rows split between north and south."""
    header, data, was_text = load(rows)
    tally = Counter()
    for row in data:
        if clean(row.get("cost_centre")) == "1001":
            region = region_of(row.get("site")) or "(none)"
            tally[region] += 1
    return dict(tally)


def unknown_sites_on_1001(rows):
    """Sites on 1001 rows that tables.sites has no region for; they went south by the rule above."""
    header, data, was_text = load(rows)
    out = set()
    for row in data:
        if clean(row.get("cost_centre")) == "1001" and not region_of(row.get("site")):
            out.add(clean(row.get("site")).upper())
    return sorted(out)


def usual_centres(rows):
    """The per-employee 'usual cost centre' table the 5500 rule uses, as sorted (employee, cc) pairs.
    Exposed so a person can look at it before trusting the rule."""
    header, data, was_text = load(rows)
    return sorted(build_context(data)["usual"].items())


def cost_by_target(rows):
    """Hours (to the nearest tenth) moved to each target. Needs readable clock times; rows without
    are skipped. Break not deducted: this is for sizing, not for pay."""
    from paysuite.core import dates
    header, data, was_text = load(rows)
    ctx = build_context(data)
    tally = Counter()
    for row in data:
        cc = clean(row.get("cost_centre"))
        for old, fn in MERGES:
            if cc != old:
                continue
            new = fn(row, ctx)
            a = dates.parse_stamp(clean(row.get("clock_in")))
            b = dates.parse_stamp(clean(row.get("clock_out")))
            if new is None or a is None or b is None or b <= a:
                continue
            tally[new] += b - a
    return {k: round(v / 60.0, 1) for k, v in tally.items()}
