"""Who may do what.

Roles, lowest to highest:

    viewer         look only
    clerk          day to day: raise re-run requests, export
    supervisor     clerks plus pay run scheduling and re-run decisions
    auditor        look at everything including the history log; changes nothing
    payroll_admin  everything

Auditor is NOT above supervisor, it is a side branch -- that caused a bad week in 2021 when the check
was written as a plain rank comparison.  Permissions are therefore listed per action, not derived from
rank.  RANK is only used for sorting and for "can X manage Y" on the users group.
"""

ROLES = ("viewer", "clerk", "supervisor", "auditor", "payroll_admin")

RANK = {"viewer": 1, "clerk": 2, "supervisor": 3, "auditor": 3, "payroll_admin": 9}

ALL = ROLES
EDITORS = ("supervisor", "payroll_admin")
ADMIN_ONLY = ("payroll_admin",)

# action -> roles allowed.  "group.*" entries are the fallback when there is no exact entry.
ACTIONS = {
    "sites.list": ALL,
    "sites.show": ALL,
    "sites.add": ADMIN_ONLY,
    "sites.edit": ADMIN_ONLY,
    "sites.retire": ADMIN_ONLY,
    "costcentres.list": ALL,
    "costcentres.show": ALL,
    "costcentres.note": ("clerk", "supervisor", "payroll_admin"),
    "costcentres.close": ADMIN_ONLY,
    "costcentres.reopen": ADMIN_ONLY,
    "grades.list": ALL,
    "grades.show": ALL,
    "grades.history": ALL,
    "grades.setrate": ADMIN_ONLY,
    "grades.setnight": ADMIN_ONLY,
    "users.list": ("supervisor", "auditor", "payroll_admin"),
    "users.show": ("supervisor", "auditor", "payroll_admin"),
    "users.add": ADMIN_ONLY,
    "users.setrole": ADMIN_ONLY,
    "users.scope": ADMIN_ONLY,
    "users.disable": ADMIN_ONLY,
    "users.enable": ADMIN_ONLY,
    "roles.list": ALL,
    "payruns.list": ALL,
    "payruns.show": ALL,
    "payruns.plan": EDITORS,
    "payruns.move": EDITORS,
    "payruns.lock": EDITORS,
    "payruns.cancel": ADMIN_ONLY,
    "payruns.calendar": ALL,
    "reruns.list": ALL,
    "reruns.show": ALL,
    "reruns.request": ("clerk", "supervisor", "payroll_admin"),
    "reruns.approve": EDITORS,
    "reruns.reject": EDITORS,
    "reruns.withdraw": ("clerk", "supervisor", "payroll_admin"),
    "calendar.*": ALL,
    "export.*": ("clerk", "supervisor", "auditor", "payroll_admin"),
    "inspect.*": ("supervisor", "auditor", "payroll_admin"),
    "maint.status": ALL,
    "maint.*": ADMIN_ONLY,
    "history.*": ("auditor", "payroll_admin"),
    "config.show": ALL,
    "config.*": ADMIN_ONLY,
}


class PermissionDenied(Exception):
    def __init__(self, user, role, action):
        Exception.__init__(self, "%s (%s) may not run %s" % (user, role, action))
        self.user = user
        self.role = role
        self.action = action


def roles_for(action):
    """Roles allowed to run ``action``; empty tuple for an action nobody listed."""
    if action in ACTIONS:
        return ACTIONS[action]
    group = action.split(".", 1)[0]
    return ACTIONS.get(group + ".*", ())


def can(role, action):
    return role in roles_for(action)


def lookup_role(users, login):
    """Role of ``login`` in the users register, or None for unknown / disabled users."""
    rec = users.get(login)
    if rec is None:
        return None
    if not rec.get("active", True):
        return None
    return rec.get("role")


def require(users, login, action):
    """Raise PermissionDenied unless ``login`` may run ``action``. Returns the role."""
    role = lookup_role(users, login)
    if role is None:
        raise PermissionDenied(login or "(nobody)", "none", action)
    if not can(role, action):
        raise PermissionDenied(login, role, action)
    return role


def site_in_scope(users, login, site):
    """Users can be limited to some sites (users scope).  An empty list means all sites."""
    rec = users.get(login)
    if rec is None:
        return False
    scope = rec.get("sites") or []
    if not scope:
        return True
    return site in scope


def outranks(role_a, role_b):
    return RANK.get(role_a, 0) > RANK.get(role_b, 0)


def can_manage(actor_role, target_role):
    """A payroll_admin manages anyone; nobody else manages users at all (users.* is admin only,
    this is only here for the 'users show' hint line)."""
    if actor_role == "payroll_admin":
        return True
    return False


def describe_role(role):
    text = {
        "viewer": "read-only",
        "clerk": "raise re-run requests, export data",
        "supervisor": "schedule pay runs, decide re-run requests",
        "auditor": "read everything incl. history, change nothing",
        "payroll_admin": "everything",
    }
    return text.get(role, "unknown role")


def matrix():
    """Rows of (action, [role flags]) for the 'roles matrix' command, sorted by action."""
    rows = []
    for action in sorted(ACTIONS):
        flags = ["x" if role in ACTIONS[action] else "-" for role in ROLES]
        rows.append((action, flags))
    return rows


def actions_for_role(role):
    return sorted(a for a in ACTIONS if role in ACTIONS[a])


# 2020: the supervisors asked for a "deputy" role that could lock runs but not schedule them.
# Never rolled out.  Left here in case it comes back.
# DEPUTY_EXTRA = ("payruns.lock",)
def _deputy_allowed(action):
    return action in ("payruns.list", "payruns.show", "payruns.lock")
