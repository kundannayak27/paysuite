"""Segregation of duties.

Two kinds of check live here:

* *static*: who holds which roles (from ``access.grant`` / ``access.revoke`` records), and whether any
  person holds a pair of roles that must not be combined;
* *per run*: whether the people who did the steps of one pay run are different where the rules say
  they must be.

The rules were written down by the finance director in 2018 (the "four eyes memo") and have been
tightened twice. ``CONFLICTS`` and ``RUN_RULES`` are the tables to edit; the functions should not need
touching.
"""

from collections import namedtuple

from paysuite.audit.constants import (
    EV_ACCESS, EV_REVOKE, EV_RUN_CLOSE, EV_RUN_OPEN, EV_SIGNOFF, EV_RATE_CHANGE, EV_TABLE_CHANGE,
    ROLE_ADMIN, ROLE_APPROVER, ROLE_AUDITOR, ROLE_BACS, ROLE_CLERK, ROLE_SUPERVISOR, ROLE_TABLE_OWNER,
    SEV_FAIL, SEV_INFO, SEV_WARN,
)
from paysuite.audit.constants import ALL_ROLES, clip
from paysuite.audit.trail import append, select
from paysuite.core.dates import parse_stamp

Held = namedtuple("Held", "user role since")
Finding = namedtuple("Finding", "severity rule who text")
RunRule = namedtuple("RunRule", "name first second severity text")

# Pairs of roles one person must not hold at the same time. Order does not matter.
CONFLICTS = (
    (ROLE_CLERK, ROLE_APPROVER, SEV_FAIL, "enters and approves"),
    (ROLE_APPROVER, ROLE_BACS, SEV_FAIL, "approves and releases payment"),
    (ROLE_CLERK, ROLE_BACS, SEV_FAIL, "enters and releases payment"),
    (ROLE_TABLE_OWNER, ROLE_APPROVER, SEV_WARN, "owns rate tables and approves runs"),
    (ROLE_TABLE_OWNER, ROLE_CLERK, SEV_WARN, "owns rate tables and enters time"),
    (ROLE_AUDITOR, ROLE_CLERK, SEV_FAIL, "audits and enters"),
    (ROLE_AUDITOR, ROLE_APPROVER, SEV_FAIL, "audits and approves"),
    (ROLE_AUDITOR, ROLE_BACS, SEV_FAIL, "audits and releases"),
    (ROLE_AUDITOR, ROLE_TABLE_OWNER, SEV_FAIL, "audits and owns tables"),
)

# Admin is allowed to coexist with anything except auditor, but it is always reported.
ADMIN_ALONE_NOTE = "holds the admin role"

# Steps of a run, taken from the trail. Each rule says that whoever did the first step must not have
# done the second one *on the same run*.
RUN_RULES = (
    RunRule("open-vs-close", EV_RUN_OPEN, EV_RUN_CLOSE, SEV_FAIL,
            "same person opened and closed the run"),
    RunRule("open-vs-signoff", EV_RUN_OPEN, EV_SIGNOFF, SEV_FAIL,
            "same person opened the run and signed off its exceptions"),
    RunRule("close-vs-signoff", EV_RUN_CLOSE, EV_SIGNOFF, SEV_WARN,
            "same person closed the run and signed off its exceptions"),
    RunRule("rate-vs-close", EV_RATE_CHANGE, EV_RUN_CLOSE, SEV_FAIL,
            "same person changed a rate and closed the run"),
    RunRule("table-vs-signoff", EV_TABLE_CHANGE, EV_SIGNOFF, SEV_WARN,
            "same person changed a table and signed off the run"),
)


# ---- building the picture of who holds what ----------------------------------------------------------

def _role_of(detail):
    """'role=approver' (or just 'approver') out of a grant's detail text."""
    detail = detail.strip()
    if detail.startswith("role="):
        detail = detail[5:]
    return detail.split(" ")[0].strip()


def holdings_at(trail, stamp=None):
    """List of Held as they stood at ``stamp`` (default: the end of the trail)."""
    limit = parse_stamp(stamp) if stamp else None
    held = {}
    for rec in trail.records:
        if rec.kind not in (EV_ACCESS, EV_REVOKE):
            continue
        if limit is not None and parse_stamp(rec.stamp) > limit:
            break
        role = _role_of(rec.detail)
        key = (rec.subject, role)
        if rec.kind == EV_ACCESS:
            held.setdefault(key, rec.stamp)
        else:
            held.pop(key, None)
    return sorted((Held(u, r, s) for (u, r), s in held.items()), key=lambda h: (h.user, h.role))


def roles_of(held, user):
    return sorted(h.role for h in held if h.user == user)


def users_with(held, role):
    return sorted(h.user for h in held if h.role == role)


def by_user(held):
    out = {}
    for h in held:
        out.setdefault(h.user, []).append(h.role)
    for roles in out.values():
        roles.sort()
    return out


# ---- static checks -----------------------------------------------------------------------------------

def check_holdings(held):
    """Findings for role combinations. One finding per user per conflicting pair."""
    found = []
    for user, roles in sorted(by_user(held).items()):
        for a, b, level, text in CONFLICTS:
            if a in roles and b in roles:
                found.append(Finding(level, "conflict:%s+%s" % (a, b), user, text))
        if ROLE_ADMIN in roles:
            found.append(Finding(SEV_INFO, "admin", user, ADMIN_ALONE_NOTE))
    return found


def check_minimum_cover(held):
    """There must be at least two approvers, or an approver has nobody to cover for them."""
    found = []
    approvers = users_with(held, ROLE_APPROVER)
    if len(approvers) == 0:
        found.append(Finding(SEV_FAIL, "cover:approver", "-", "nobody holds the approver role"))
    elif len(approvers) == 1:
        found.append(Finding(SEV_WARN, "cover:approver", approvers[0], "only one approver"))
    releasers = users_with(held, ROLE_BACS)
    if not releasers:
        found.append(Finding(SEV_FAIL, "cover:bacs-release", "-", "nobody can release payment"))
    return found


def stale_grants(trail, stamp, days=400):
    """Grants older than ``days`` and never re-confirmed (a later grant record resets the clock)."""
    limit = parse_stamp(stamp)
    latest = {}
    for rec in select(trail, kind=EV_ACCESS):
        latest[(rec.subject, _role_of(rec.detail))] = parse_stamp(rec.stamp)
    live = set((h.user, h.role) for h in holdings_at(trail, stamp))
    found = []
    for key, when in sorted(latest.items()):
        if key in live and (limit - when) > days * 1440:
            found.append(Finding(SEV_INFO, "stale-grant", key[0],
                                 "%s granted %d days ago" % (key[1], (limit - when) // 1440)))
    return found


# ---- per run checks ----------------------------------------------------------------------------------

def run_actors(trail, run):
    """{event kind: [actors]} for records whose subject is the run (``run:<id>``) or starts with it."""
    out = {}
    prefix = "run:%s" % run
    for rec in trail.records:
        if rec.subject == prefix or rec.subject.startswith(prefix + "/") or rec.subject.startswith(
                prefix + ":"):
            out.setdefault(rec.kind, [])
            if rec.actor not in out[rec.kind]:
                out[rec.kind].append(rec.actor)
    return out


def check_run(trail, run, rules=RUN_RULES):
    """Apply each run rule to what the trail says happened on one run."""
    actors = run_actors(trail, run)
    found = []
    for rule in rules:
        first = set(actors.get(rule.first, ()))
        second = set(actors.get(rule.second, ()))
        for who in sorted(first & second):
            found.append(Finding(rule.severity, "run:%s:%s" % (run, rule.name), who, rule.text))
    if EV_RUN_CLOSE not in actors:
        found.append(Finding(SEV_INFO, "run:%s:open" % run, "-", "run has no close record"))
    return found


def runs_in(trail):
    seen = []
    for rec in trail.records:
        if rec.subject.startswith("run:"):
            ident = rec.subject[4:].split("/")[0].split(":")[0]
            if ident not in seen:
                seen.append(ident)
    return seen


def check_all_runs(trail):
    found = []
    for run in runs_in(trail):
        found.extend(check_run(trail, run))
    return found


def check_actor_roles(trail, rules=None):
    """Did people do things their role at the time did not allow?

    ``rules`` maps event kind to the role required; the default is below. Records by users with no
    grants at all are reported once (the old import made a lot of those).
    """
    need = rules or ACTION_ROLES
    found = []
    unknown_reported = set()
    for rec in trail.records:
        role = need.get(rec.kind)
        if role is None:
            continue
        held = holdings_at(trail, rec.stamp)
        mine = roles_of(held, rec.actor)
        if not mine:
            if rec.actor not in unknown_reported:
                unknown_reported.add(rec.actor)
                found.append(Finding(SEV_WARN, "no-grants", rec.actor,
                                     "acts at #%d with no role on record" % rec.seq))
            continue
        if role not in mine and ROLE_ADMIN not in mine:
            found.append(Finding(SEV_FAIL, "wrong-role:%s" % rec.kind, rec.actor,
                                 "#%d %s needs %s, holds %s" % (rec.seq, rec.kind, role, ",".join(mine))))
    return found


ACTION_ROLES = {
    EV_RUN_CLOSE: ROLE_APPROVER,
    EV_RATE_CHANGE: ROLE_TABLE_OWNER,
    EV_TABLE_CHANGE: ROLE_TABLE_OWNER,
    EV_SIGNOFF: ROLE_SUPERVISOR,
}


# ---- summary -----------------------------------------------------------------------------------------

def worst(findings):
    if not findings:
        return SEV_INFO
    return max(f.severity for f in findings)


def count_by_severity(findings):
    out = {SEV_INFO: 0, SEV_WARN: 0, SEV_FAIL: 0}
    for f in findings:
        out[f.severity] = out.get(f.severity, 0) + 1
    return out


def full_review(trail, stamp=None):
    """Everything above in one list, worst first."""
    held = holdings_at(trail, stamp)
    found = []
    found.extend(check_holdings(held))
    found.extend(check_minimum_cover(held))
    if stamp:
        found.extend(stale_grants(trail, stamp))
    found.extend(check_all_runs(trail))
    found.extend(check_actor_roles(trail))
    found.sort(key=lambda f: (-f.severity, f.rule, f.who))
    return found


def render(findings):
    from paysuite.audit.constants import severity_name
    if not findings:
        return ["no segregation findings"]
    return ["%-5s %-34s %-10s %s" % (severity_name(f.severity), f.rule, f.who, f.text)
            for f in findings]


def may_cover(held, absent, stand_in):
    """Whether ``stand_in`` could cover ``absent``'s roles without creating a conflict."""
    mine = set(roles_of(held, stand_in)) | set(roles_of(held, absent))
    for a, b, level, _text in CONFLICTS:
        if level == SEV_FAIL and a in mine and b in mine:
            return False
    return True


# deprecated: the 2018 version took a dict of user -> list of roles.  The payroll team's spreadsheet
# export still calls it, so it stays.
def check_roles_dict(roles_by_user):
    held = []
    for user, roles in roles_by_user.items():
        for role in roles:
            held.append(Held(user, role, "0000-00-00 00:00"))
    return check_holdings(held)


# ---- access grants and the quarterly review --------------------------------------------------

Review = namedtuple("Review", "user roles last_seen days_idle flags")


class AccessError(Exception):
    pass


def grant(trail, stamp, admin, user, role, reason=""):
    """Grant a role, refusing combinations the conflict table forbids outright."""
    if role not in ALL_ROLES:
        raise AccessError("unknown role %r" % role)
    if user == admin and role != ROLE_ADMIN:
        raise AccessError("nobody grants themselves a role")
    held = holdings_at(trail, stamp)
    mine = roles_of(held, user)
    if role in mine:
        raise AccessError("%s already holds %s" % (user, role))
    for a, b, level, text in CONFLICTS:
        if level == SEV_FAIL and ((role == a and b in mine) or (role == b and a in mine)):
            raise AccessError("%s would %s" % (user, text))
    detail = "role=%s" % role
    if reason:
        detail += " " + clip(reason, 80)
    return append(trail, stamp, admin, EV_ACCESS, user, detail)


def revoke(trail, stamp, admin, user, role, reason=""):
    held = holdings_at(trail, stamp)
    if role not in roles_of(held, user):
        raise AccessError("%s does not hold %s" % (user, role))
    detail = "role=%s" % role
    if reason:
        detail += " " + clip(reason, 80)
    return append(trail, stamp, admin, EV_REVOKE, user, detail)


def revoke_all(trail, stamp, admin, user, reason="leaver"):
    """Revoke every role a user holds (leaver process)."""
    for role in roles_of(holdings_at(trail, stamp), user):
        trail = revoke(trail, stamp, admin, user, role, reason)
    return trail


def last_activity(trail, user):
    """Stamp of the user's latest non-access record, or None."""
    last = None
    for rec in trail.records:
        if rec.actor == user and rec.kind not in (EV_ACCESS, EV_REVOKE):
            last = rec.stamp
    return last


def review_list(trail, stamp, idle_days=90):
    """One Review per user who holds a role, with flags for the approver to look at."""
    held = holdings_at(trail, stamp)
    now = parse_stamp(stamp)
    out = []
    for user, roles in sorted(by_user(held).items()):
        seen = last_activity(trail, user)
        idle = (now - parse_stamp(seen)) // 1440 if seen else None
        flags = []
        if seen is None:
            flags.append("never active")
        elif idle > idle_days:
            flags.append("idle %d days" % idle)
        if len(roles) > 2:
            flags.append("%d roles" % len(roles))
        if ROLE_ADMIN in roles and len(roles) > 1:
            flags.append("admin with other roles")
        out.append(Review(user, roles, seen, idle, flags))
    return out


def grants_by_admin(trail):
    """How many grants each admin has made -- a lopsided count is worth asking about."""
    out = {}
    for rec in select(trail, kind=EV_ACCESS):
        out[rec.actor] = out.get(rec.actor, 0) + 1
    return out


def render_review(reviews):
    lines = []
    for r in reviews:
        lines.append("%-10s %-32s %-16s %s" % (r.user, ",".join(r.roles), r.last_seen or "never",
                                              "; ".join(r.flags)))
    return lines or ["nobody holds a role"]
