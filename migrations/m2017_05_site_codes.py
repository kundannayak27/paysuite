# Site code changes, May 2017.
#
# The estates team renumbered the sites when the second Manchester building opened and Bristol
# closed its first two units. Terminals were reflashed over the May bank holiday weekend; anything
# clocked before that still carries the old code.
#
#   old code  new code  note
#   MAN       MAN1      single Manchester site until 2017-05-08
#   MAN       MAN2      from 2017-05-08, airport city cost centres only (see AIRPORT_CCS)
#   BHM       BHM2      BHM1 closed, Hams Hall is BHM2
#   LDS       LDS1
#   GLA       GLA1
#   BRS       BRS3      BRS1 and BRS2 closed; BRS3 is Avonmouth
#   NCL       NCL1
#   LON       LON1      Park Royal. Barking (LON2) was never called plain LON
#   HEA, LHR1 LHR       Heathrow
#
# Style note: no classes here, just generators, because that is what the previous version of this
# script was and the diff against it is easier to read. -- MW

from paysuite.core import dates

SPLIT_DAY = "2017-05-08"
AIRPORT_CCS = ("7465", "7607")     # air freight handling, customs clearance

STRAIGHT = {
    "BHM": "BHM2",
    "LDS": "LDS1",
    "GLA": "GLA1",
    "BRS": "BRS3",
    "NCL": "NCL1",
    "LON": "LON1",
    "HEA": "LHR",
    "LHR1": "LHR",
}
# TODO: BRS1 and BRS2 rows should be moved by hand if any turn up; they closed in 2015 so none should.
CLOSED_UNITS = ("BRS1", "BRS2", "BHM1")


def describe():
    return ("Site code change of May 2017: MAN splits into MAN1 and MAN2 on 2017-05-08 (MAN2 only for "
            "airport city cost centres), and BHM, LDS, GLA, BRS, NCL, LON, HEA and LHR1 take their "
            "numbered codes. A MAN row whose clock-in is not a valid time cannot be placed and is left "
            "as MAN. Closed units (BRS1, BRS2, BHM1) are reported and left.")


def _tidy(value):
    if value is None:
        return ""
    return str(value).strip().upper()


def _text_to_rows(text):
    lines = [x for x in text.splitlines() if x.strip()]
    head = [h.strip() for h in lines[0].split(",")]
    rows = []
    for x in lines[1:]:
        cells = x.split(",")
        cells += [""] * (len(head) - len(cells))
        rows.append(dict(zip(head, cells)))
    return head, rows


def _rows_to_text(head, rows):
    return "\n".join([",".join(head)] + [",".join(str(r.get(h, "")) for h in head) for r in rows]) + "\n"


def _day(row):
    """ISO day of the clock-in, or None."""
    stamp = dates.parse_stamp(str(row.get("clock_in", "")).strip())
    if stamp is None:
        return None
    return dates.day_text(dates.day_of(stamp))


def decide(row):
    """What should the site on this row be? Returns (new_site, why).

    ``new_site`` is None when the row is to be left as it is. ``why`` is a short word for the report:
    renamed, split, current, unplaced, closed, other.
    """
    old = _tidy(row.get("site"))
    if old == "MAN":
        day = _day(row)
        if day is None:
            return None, "unplaced"
        if day < SPLIT_DAY:
            return "MAN1", "split"
        cc = str(row.get("cost_centre", "")).strip()
        if cc in AIRPORT_CCS:
            return "MAN2", "split"
        return "MAN1", "split"
    if old in STRAIGHT:
        return STRAIGHT[old], "renamed"
    if old in CLOSED_UNITS:
        return None, "closed"
    return None, "other"


def _walk(rows):
    """Yield (row number, row, new site, why) for every row, 1-based."""
    n = 0
    for row in rows:
        n += 1
        new, why = decide(row)
        yield n, row, new, why


def plan(rows):
    if isinstance(rows, str):
        _, rows = _text_to_rows(rows)
    out = []
    for n, row, new, why in _walk(rows):
        if why in ("closed", "unplaced"):
            out.append((n, "site", row.get("site"), None, why))
        elif new is not None and new != row.get("site"):
            out.append((n, "site", row.get("site"), new, why))
    return out


def apply(rows):
    as_text = isinstance(rows, str)
    if as_text:
        head, rows = _text_to_rows(rows)
    result = []
    for n, row, new, why in _walk(rows):
        row = dict(row)
        if new is not None:
            row["site"] = new
        result.append(row)
    if as_text:
        return _rows_to_text(head, result)
    return result


def summary(rows):
    """{why: count} for a quick look before applying."""
    tally = {}
    if isinstance(rows, str):
        _, rows = _text_to_rows(rows)
    for n, row, new, why in _walk(rows):
        tally[why] = tally.get(why, 0) + 1
    return tally


def sites_after(rows):
    """Sorted distinct sites in the migrated data, to eyeball against Annex B."""
    seen = set()
    for r in apply(rows if not isinstance(rows, str) else _text_to_rows(rows)[1]):
        seen.add(_tidy(r.get("site")))
    return sorted(seen)


# --- the same change for the allowance lookup table, which used to be kept as a text file ----------
# The file is gone (the table lives in tables.sites now) but this is how the old one was upgraded and
# it is a useful worked example for the next change.

def rename_in_pairs(pairs):
    """pairs: iterable of (site, value). Returns the list with the old site codes replaced.

    MAN is mapped to MAN1 -- an allowance table has no cost centre to decide with.
    """
    out = []
    for site, value in pairs:
        site = _tidy(site)
        site = "MAN1" if site == "MAN" else STRAIGHT.get(site, site)
        out.append((site, value))
    return out


# --- checks added after the first run (MW, 2017-05-16) ----------------------------------------------
# The Tuesday after the change two sites reported shifts with the wrong site. Both turned out to be
# the terminals not reflashed; these were written to prove that the stored data was not at fault.

def unplaced(rows):
    """Row numbers of MAN rows that could not be placed (no readable clock-in)."""
    if isinstance(rows, str):
        _, rows = _text_to_rows(rows)
    out = []
    for n, row, new, why in _walk(rows):
        if why == "unplaced":
            out.append(n)
    return out


def by_old_code(rows):
    """{old code: {new code: count}} -- the cross tab the estates team asked for."""
    if isinstance(rows, str):
        _, rows = _text_to_rows(rows)
    table = {}
    for n, row, new, why in _walk(rows):
        old = _tidy(row.get("site"))
        target = new if new is not None else old
        inner = table.setdefault(old, {})
        inner[target] = inner.get(target, 0) + 1
    return table


def cross_tab_lines(rows):
    lines = []
    table = by_old_code(rows)
    for old in sorted(table):
        for new in sorted(table[old]):
            lines.append("%-6s -> %-6s %6d" % (old, new, table[old][new]))
    return lines


def lingering(rows):
    """Rows still carrying an old code after apply(): old codes are the keys of STRAIGHT plus MAN."""
    if isinstance(rows, str):
        _, rows = _text_to_rows(rows)
    old_codes = set(STRAIGHT) | set(["MAN"])
    out = []
    n = 0
    for row in apply(rows):
        n += 1
        if _tidy(row.get("site")) in old_codes:
            out.append(n)
    return out


def manchester_split(rows):
    """(MAN1 rows, MAN2 rows) after the change, counting only rows that were plain MAN before."""
    if isinstance(rows, str):
        _, rows = _text_to_rows(rows)
    one = two = 0
    for n, row, new, why in _walk(rows):
        if _tidy(row.get("site")) == "MAN":
            if new == "MAN1":
                one += 1
            elif new == "MAN2":
                two += 1
    return one, two


def allowance_effect(rows):
    """Sites whose location allowance differs before and after (there are none today: only LON1, LON2
    and LHR carry one, and LON -> LON1, HEA/LHR1 -> LHR keep it). A non-empty answer means somebody
    added an allowance to a site this script renames and nobody told us."""
    from paysuite.tables import sites
    odd = []
    for old, new in sorted(STRAIGHT.items()):
        before = sites.allowance_for(old)
        after = sites.allowance_for(new)
        if before != after:
            odd.append((old, before, new, after))
    return odd


def prefix_clash(site):
    """True if an unmigrated code could be mistaken for a migrated one (LON vs LON1 ...). Used by
    the hand-keyed correction screen, which only wants to warn."""
    site = _tidy(site)
    for old, new in STRAIGHT.items():
        if site == old:
            return True
    return site == "MAN"
