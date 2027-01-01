"""users and roles groups.

There are no passwords: the tool trusts the login name given with --user (or the config file) and
the office machines are the only place it runs.  What a user may do comes from the role in
users.json and the table in perms.py.

    users list [--role R] [--all]
    users show LOGIN
    users add LOGIN --name N --role R [--sites MAN1,MAN2]
    users setrole LOGIN ROLE [--yes]
    users scope LOGIN [SITES...]          no sites = all sites
    users disable LOGIN [--yes]
    users enable LOGIN
    users whoami
    roles list
    roles matrix
    roles can ROLE ACTION
    roles explain ACTION
"""

from paysuite.admin import perms
from paysuite.admin import tablefmt
from paysuite.admin.context import (AdminError, EXIT_MISSING, EXIT_OK, EXIT_REFUSED, describe_day,
                                    is_yes, need_text, split_list)
from paysuite.admin.store import normalise_code

LOGIN_OK = "abcdefghijklmnopqrstuvwxyz0123456789._-"

# (name, handler, help, action, takes) -- the arguments are added in _wire below
USER_COMMANDS = (
    ("list", "u_list", "list users", "users.list", True),
    ("show", "u_show", "one user", "users.show", True),
    ("add", "u_add", "add a user", "users.add", False),
    ("setrole", "u_setrole", "change a user's role", "users.setrole", False),
    ("scope", "u_scope", "limit a user to some sites", "users.scope", False),
    ("disable", "u_disable", "stop a user logging in", "users.disable", False),
    ("enable", "u_enable", "let a disabled user back in", "users.enable", False),
    ("whoami", "u_whoami", "who the tool thinks you are", "roles.list", True),
)


def register(sub):
    grp = sub.add_parser("users", help="users and their roles")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True
    mod = globals()
    for name, handler, text, action, reads in USER_COMMANDS:
        p = gsub.add_parser(name, help=text)
        _wire(p, name)
        p.set_defaults(func=mod[handler], action=action, reads=reads)

    rgrp = sub.add_parser("roles", help="what the roles may do")
    rsub = rgrp.add_subparsers(dest="command", metavar="command")
    rsub.required = True
    p = rsub.add_parser("list")
    p.set_defaults(func=r_list, action="roles.list", reads=True)
    p = rsub.add_parser("matrix")
    p.set_defaults(func=r_matrix, action="roles.list", reads=True)
    p = rsub.add_parser("can")
    p.add_argument("role")
    p.add_argument("what")
    p.set_defaults(func=r_can, action="roles.list", reads=True)
    p = rsub.add_parser("explain")
    p.add_argument("what")
    p.set_defaults(func=r_explain, action="roles.list", reads=True)


def _wire(p, name):
    if name == "list":
        p.add_argument("--role", choices=perms.ROLES)
        p.add_argument("--all", action="store_true", help="include disabled users")
    elif name in ("show", "enable"):
        p.add_argument("login")
    elif name == "add":
        p.add_argument("login")
        p.add_argument("--name", required=True)
        p.add_argument("--role", required=True, choices=perms.ROLES)
        p.add_argument("--sites", default="")
    elif name == "setrole":
        p.add_argument("login")
        p.add_argument("role", choices=perms.ROLES)
        p.add_argument("--yes", action="store_true")
    elif name == "scope":
        p.add_argument("login")
        p.add_argument("sites", nargs="*")
    elif name == "disable":
        p.add_argument("login")
        p.add_argument("--yes", action="store_true")


def valid_login(text):
    if not text or len(text) > 20:
        return False
    for ch in text:
        if ch not in LOGIN_OK:
            return False
    return True


def _user(ctx, login):
    login = login.strip().lower()
    users = ctx.store.load("users")
    if login not in users:
        raise AdminError("no such user: %s" % login, EXIT_MISSING)
    return login, users[login]


def _active_admins(users):
    n = 0
    for rec in users.values():
        if rec.get("role") == "payroll_admin" and rec.get("active", True):
            n += 1
    return n


def u_list(args, ctx):
    users = ctx.store.load("users")
    rows = []
    for login in sorted(users):
        rec = users[login]
        if not args.all and not rec.get("active", True):
            continue
        if args.role and rec.get("role") != args.role:
            continue
        scope = ",".join(rec.get("sites") or []) or "all"
        rows.append((login, rec.get("name", ""), rec.get("role", "?"), scope,
                     "" if rec.get("active", True) else "disabled"))
    ctx.table(["Login", "Name", "Role", "Sites", "State"], rows)
    return EXIT_OK


def u_show(args, ctx):
    login, rec = _user(ctx, args.login)
    role = rec.get("role", "?")
    pairs = [
        ("Login", login),
        ("Name", rec.get("name", "")),
        ("Role", "%s (%s)" % (role, perms.describe_role(role))),
        ("Sites", ", ".join(rec.get("sites") or []) or "all"),
        ("Enabled", tablefmt.yes_no(rec.get("active", True))),
        ("Created", rec.get("created", "?")),
    ]
    ctx.say_lines(tablefmt.key_value_block(pairs))
    allowed = perms.actions_for_role(role)
    ctx.say("")
    ctx.say("  may run %s" % tablefmt.plural(len(allowed), "action"))
    return EXIT_OK


def u_add(args, ctx):
    login = args.login.strip().lower()
    if not valid_login(login):
        raise AdminError("login %r: up to 20 of a-z 0-9 . _ -" % args.login)
    users = ctx.store.load("users")
    if login in users:
        raise AdminError("user %s already exists" % login)
    name = need_text(args.name, "name")
    sites = split_list(args.sites)
    known = ctx.store.load("sites")
    for code in sites:
        if code not in known:
            raise AdminError("site %s is not in the site register" % code)
    users[login] = {"name": name, "role": args.role, "active": True, "sites": sites,
                    "created": describe_day(ctx.today_day())[:10]}
    ctx.store.touch("users")
    ctx.store.flush()
    ctx.say("added %s as %s" % (login, args.role))
    return EXIT_OK


def u_setrole(args, ctx):
    login, rec = _user(ctx, args.login)
    old = rec.get("role")
    if old == args.role:
        ctx.say("%s is already %s" % (login, old))
        return EXIT_MISSING
    users = ctx.store.load("users")
    if old == "payroll_admin" and rec.get("active", True) and _active_admins(users) <= 1:
        raise AdminError("%s is the last payroll_admin; make another one first" % login, EXIT_REFUSED)
    if login == ctx.user and not args.yes:
        raise AdminError("changing your own role needs --yes", EXIT_REFUSED)
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Change %s from %s to %s? [y/N] " % (login, old, args.role))
        if not is_yes(answer):
            ctx.say("role unchanged")
            return EXIT_REFUSED
    rec["role"] = args.role
    ctx.store.touch("users")
    ctx.store.flush()
    ctx.say("%s is now %s" % (login, args.role))
    return EXIT_OK


def u_scope(args, ctx):
    login, rec = _user(ctx, args.login)
    sites = [normalise_code(s) for s in args.sites]
    known = ctx.store.load("sites")
    for code in sites:
        if code not in known:
            raise AdminError("site %s is not in the site register" % code)
    rec["sites"] = sorted(set(sites))
    ctx.store.touch("users")
    ctx.store.flush()
    if sites:
        ctx.say("%s limited to %s" % (login, ", ".join(rec["sites"])))
    else:
        ctx.say("%s may see all sites" % login)
    return EXIT_OK


def u_disable(args, ctx):
    login, rec = _user(ctx, args.login)
    if not rec.get("active", True):
        ctx.say("%s is already disabled" % login)
        return EXIT_MISSING
    users = ctx.store.load("users")
    if rec.get("role") == "payroll_admin" and _active_admins(users) <= 1:
        raise AdminError("%s is the last payroll_admin" % login, EXIT_REFUSED)
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Disable %s (%s)? [y/N] " % (login, rec.get("name", "")))
        if not is_yes(answer):
            ctx.say("still enabled")
            return EXIT_REFUSED
    rec["active"] = False
    ctx.store.touch("users")
    ctx.store.flush()
    ctx.say("%s disabled" % login)
    return EXIT_OK


def u_enable(args, ctx):
    login, rec = _user(ctx, args.login)
    if rec.get("active", True):
        ctx.say("%s is not disabled" % login)
        return EXIT_MISSING
    rec["active"] = True
    ctx.store.touch("users")
    ctx.store.flush()
    ctx.say("%s enabled" % login)
    return EXIT_OK


def u_whoami(args, ctx):
    role = ctx.role()
    if role is None:
        ctx.say("%s: not a known active user" % (ctx.user or "(no user given)"))
        return EXIT_MISSING
    ctx.say("%s, role %s" % (ctx.user, role))
    return EXIT_OK


def r_list(args, ctx):
    users = ctx.store.load("users")
    counts = {}
    for rec in users.values():
        if rec.get("active", True):
            counts[rec.get("role")] = counts.get(rec.get("role"), 0) + 1
    rows = [(r, perms.describe_role(r), counts.get(r, 0)) for r in perms.ROLES]
    ctx.table(["Role", "May", "Users"], rows, "llr")
    return EXIT_OK


def r_matrix(args, ctx):
    rows = []
    for action, flags in perms.matrix():
        rows.append([action] + flags)
    ctx.table(["Action"] + [r[:5] for r in perms.ROLES], rows)
    return EXIT_OK


def r_can(args, ctx):
    if args.role not in perms.ROLES:
        raise AdminError("unknown role %s" % args.role)
    allowed = perms.can(args.role, args.what)
    if not perms.roles_for(args.what):
        ctx.say("%s is not an action the tool knows" % args.what)
        return EXIT_MISSING
    ctx.say("%s %s %s" % (args.role, "may run" if allowed else "may not run", args.what))
    return EXIT_OK if allowed else EXIT_REFUSED


def r_explain(args, ctx):
    roles = perms.roles_for(args.what)
    if not roles:
        ctx.say("%s is not an action the tool knows" % args.what)
        return EXIT_MISSING
    users = ctx.store.load("users")
    ctx.say("%s may be run by: %s" % (args.what, ", ".join(roles)))
    who = []
    for login in sorted(users):
        rec = users[login]
        if rec.get("active", True) and rec.get("role") in roles:
            who.append(login)
    ctx.say("active users who can: %s" % (", ".join(who) or "nobody"))
    return EXIT_OK
