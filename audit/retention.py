"""Retention policy and purge planning.

The policy is a table: for each kind of archived thing, how many months after the end of its pay
period it must be kept, and whether a legal hold overrides the date. The purge planner only ever
*plans*: it returns a list of what could go and why, and a separate function executes a plan against
an archive after somebody has signed it (see ``signoff``).

Months are calendar months from the last day of the period (periods.age_in_months).
"""

from collections import namedtuple

from paysuite.audit import periods
from paysuite.audit.constants import EV_NOTE, clip
from paysuite.core.dates import parse_stamp

Rule = namedtuple("Rule", "kind months basis note")
Candidate = namedtuple("Candidate", "period kind name months_old keep_months action why")

# actions in a plan
KEEP = "keep"
PURGE = "purge"
HELD = "held"
REVIEW = "review"

BASIS_STATUTE = "statute"       # we may not delete earlier
BASIS_POLICY = "policy"         # our own choice
BASIS_AUDIT = "audit"           # the auditors want it that long

# Months to keep, by report kind. 'register' is the pay record itself: six years plus the current
# year under the record-keeping rules, which the 2018 memo rounded to 84 months.
DEFAULT_RULES = (
    Rule("register", 84, BASIS_STATUTE, "pay records"),
    Rule("payslips", 84, BASIS_STATUTE, "copies of what employees were given"),
    Rule("bacs", 84, BASIS_STATUTE, "payment files and totals"),
    Rule("costing", 48, BASIS_POLICY, "finance asked for four years"),
    Rule("exceptions", 60, BASIS_AUDIT, "exception reports and their sign-offs"),
    Rule("accruals", 36, BASIS_POLICY, ""),
    Rule("extract", 24, BASIS_POLICY, "auditor extracts are reproducible from the register"),
    Rule("other", 24, BASIS_POLICY, ""),
)

TRAIL_MONTHS = 120      # trail files are kept ten years, longer than anything they describe


class Policy(object):
    """Rule table with lookups. Not much more than a dict, but the 2021 review wanted overrides."""

    def __init__(self, rules=DEFAULT_RULES):
        self._rules = dict((r.kind, r) for r in rules)
        self._overrides = {}

    def rule_for(self, kind):
        return self._rules.get(kind, self._rules["other"])

    def months_for(self, period, kind):
        """Months to keep, honouring a per-period override (used for the 2020 restatement)."""
        if (period, kind) in self._overrides:
            return self._overrides[(period, kind)]
        return self.rule_for(kind).months

    def override(self, period, kind, months, reason):
        if months < self.rule_for(kind).months and self.rule_for(kind).basis == BASIS_STATUTE:
            raise ValueError("cannot shorten a statutory period")
        self._overrides[(period, kind)] = months
        return clip(reason, 80)

    def kinds(self):
        return sorted(self._rules)


def decide(policy, row, today):
    """Candidate for one index row (an archive.IndexRow, or anything with the same fields)."""
    age = periods.age_in_months(row.period, today)
    keep = policy.months_for(row.period, row.kind)
    hold = getattr(row, "hold", "")
    if hold:
        return Candidate(row.period, row.kind, row.name, age, keep, HELD, "hold: %s" % hold)
    if age < 0:
        return Candidate(row.period, row.kind, row.name, age, keep, KEEP, "period still open")
    if age < keep:
        return Candidate(row.period, row.kind, row.name, age, keep, KEEP,
                         "%d months left" % (keep - age))
    rule = policy.rule_for(row.kind)
    if rule.basis == BASIS_STATUTE and age < keep + 6:
        # A six month grace on statutory kinds: payroll asked for a pause after the 2019 mistake
        return Candidate(row.period, row.kind, row.name, age, keep, REVIEW,
                         "statutory period just ended; confirm with finance")
    return Candidate(row.period, row.kind, row.name, age, keep, PURGE,
                     "%d months old, kept %d" % (age, keep))


def plan(policy, rows, today):
    """Candidates for all rows, ordered period then kind then name."""
    out = [decide(policy, row, today) for row in rows]
    out.sort(key=lambda c: (periods.sort_key(c.period), c.kind, c.name))
    return out


def purgeable(candidates):
    return [c for c in candidates if c.action == PURGE]


def counts(candidates):
    out = {KEEP: 0, PURGE: 0, HELD: 0, REVIEW: 0}
    for c in candidates:
        out[c.action] += 1
    return out


def whole_periods(candidates):
    """Periods where *every* row is purgeable -- those can be removed as a folder."""
    state = {}
    for c in candidates:
        ok = state.get(c.period, True)
        state[c.period] = ok and c.action == PURGE
    return sorted(p for p, ok in state.items() if ok)


def blocked_periods(candidates):
    """Periods with at least one row that is held or under review, and so cannot go whole."""
    out = set()
    for c in candidates:
        if c.action in (HELD, REVIEW):
            out.add(c.period)
    return sorted(out)


def plan_text(candidates, only=None):
    lines = []
    for c in candidates:
        if only is not None and c.action not in only:
            continue
        lines.append("%-6s %-9s %-10s %-24s %3d/%-3d  %s" % (
            c.action, c.period, c.kind, c.name, c.months_old, c.keep_months, c.why))
    return lines


def plan_digest(candidates):
    """Digest of the purge list, so that a sign-off can name exactly what it approved."""
    from paysuite.audit.hashing import sha256_text
    body = "\n".join("%s/%s/%s" % (c.period, c.kind, c.name) for c in purgeable(candidates))
    return sha256_text(body)


def execute(archive, candidates, approved_digest, reason):
    """Remove the purgeable files from an ``archive.ReportArchive``.

    ``approved_digest`` must equal ``plan_digest(candidates)``; a plan that changed after sign-off
    is refused. Returns the list of rows removed. Sealed periods are reopened by the caller first --
    this function never reopens anything.
    """
    if approved_digest != plan_digest(candidates):
        raise ValueError("plan has changed since it was approved")
    removed = []
    for c in purgeable(candidates):
        removed.append(archive.remove(c.period, c.kind, c.name, reason))
    return removed


def trail_retention(trail, today_stamp, months=TRAIL_MONTHS):
    """Records older than the trail retention period. Trails are never trimmed in place; this only
    says whether a whole old trail file could be retired."""
    from paysuite.core.dates import parse_stamp, day_of
    if not trail.records:
        return []
    today = day_of(parse_stamp(today_stamp))
    limit_days = months * 30
    return [r for r in trail.records if today - day_of(parse_stamp(r.stamp)) > limit_days]


def whole_trail_expired(trail, today_stamp, months=TRAIL_MONTHS):
    if not trail.records:
        return False
    return len(trail_retention(trail, today_stamp, months)) == len(trail.records)


def next_purge_date(policy, row):
    """Day ordinal on which a row first becomes purgeable (period end plus months, plus grace)."""
    first, last = periods.bounds(row.period)
    from datetime import date
    then = date.fromordinal(last)
    months = policy.months_for(row.period, row.kind)
    total = then.year * 12 + (then.month - 1) + months
    year, month = divmod(total, 12)
    day = min(then.day, _month_length(year, month + 1))
    return date(year, month + 1, day).toordinal()


def _month_length(year, month):
    if month == 12:
        return 31
    return (date_ordinal(year, month + 1) - date_ordinal(year, month))


def date_ordinal(year, month):
    from datetime import date
    return date(year, month, 1).toordinal()


def forecast(policy, rows, today, horizon_days=365):
    """Rows that will become purgeable in the next ``horizon_days``, with the day each does."""
    out = []
    for row in rows:
        due = next_purge_date(policy, row)
        if today < due <= today + horizon_days and not getattr(row, "hold", ""):
            out.append((due, row))
    out.sort(key=lambda item: (item[0], item[1].period, item[1].kind, item[1].name))
    return out


def audit_note(trail_append, stamp, actor, candidates, digest):
    """Record a plan in a trail via the supplied ``append``-style callable (see trail.append)."""
    c = counts(candidates)
    return trail_append(stamp, actor, EV_NOTE, "retention:plan",
                        "purge %d keep %d held %d review %d digest %s" % (
                            c[PURGE], c[KEEP], c[HELD], c[REVIEW], digest[:16]))


# ---- legal and audit holds -------------------------------------------------------------------

Hold = namedtuple("Hold", "ident period kind pattern requested_by stamp reason released_by released")

HOLD_ANY = "*"


class HoldError(Exception):
    pass


def next_hold_ident(holds):
    top = 0
    for h in holds:
        if h.ident.startswith("H") and h.ident[1:].isdigit():
            top = max(top, int(h.ident[1:]))
    return "H%03d" % (top + 1)


def place_hold(holds, period, kind, pattern, who, stamp, reason):
    """Add a hold. ``kind`` may be '*'; ``pattern`` is a file name prefix or '*'."""
    if parse_stamp(stamp) is None:
        raise HoldError("bad stamp")
    reason = clip(reason, 120).strip()
    if not reason:
        raise HoldError("a hold needs a reason")
    h = Hold(next_hold_ident(holds), period, kind, pattern, who, stamp, reason, "", "")
    return list(holds) + [h]


def release_hold(holds, ident, who, stamp):
    out = []
    found = False
    for h in holds:
        if h.ident == ident:
            if h.released:
                raise HoldError("%s already released" % ident)
            if h.requested_by == who:
                raise HoldError("the person who asked for a hold cannot release it")
            h = h._replace(released_by=who, released=stamp)
            found = True
        out.append(h)
    if not found:
        raise HoldError("no hold %s" % ident)
    return out


def active_holds(holds):
    return [h for h in holds if not h.released]


def hold_matches(hold, period, kind, name):
    if hold.period != HOLD_ANY and hold.period != period:
        return False
    if hold.kind != HOLD_ANY and hold.kind != kind:
        return False
    if hold.pattern != HOLD_ANY and not name.startswith(hold.pattern):
        return False
    return True


def holds_on(holds, period, kind, name):
    return [h for h in active_holds(holds) if hold_matches(h, period, kind, name)]


def apply_holds_to_archive(holds, archive):
    """Set or clear the archive's hold tag on every row. Returns (set, cleared) counts."""
    set_n = 0
    clear_n = 0
    for row in archive.rows():
        mine = holds_on(holds, row.period, row.kind, row.name)
        if mine and not row.hold:
            archive.place_hold(row.period, row.kind, row.name, mine[0].ident + " " + mine[0].reason)
            set_n += 1
        elif not mine and row.hold and row.hold[:1] == "H":
            archive.release_hold(row.period, row.kind, row.name)
            clear_n += 1
    return set_n, clear_n


def holds_to_text(holds):
    return "".join("\t".join(h) + "\n" for h in holds)


def holds_from_text(text):
    out = []
    for raw in text.splitlines():
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        while len(parts) < 9:
            parts.append("")
        out.append(Hold(*parts[:9]))
    return out


def render_holds(holds):
    lines = []
    for h in holds:
        state = "released %s by %s" % (h.released, h.released_by) if h.released else "active"
        lines.append("%s %-9s %-10s %-12s %-8s %s  %s" % (h.ident, h.period, h.kind, h.pattern,
                                                       h.requested_by, state, h.reason))
    return lines or ["no holds"]


def stale_holds(holds, stamp, days=730):
    """Active holds older than ``days`` -- somebody should be asked if they are still needed."""
    limit = parse_stamp(stamp) - days * 1440
    return [h for h in active_holds(holds) if parse_stamp(h.stamp) < limit]
