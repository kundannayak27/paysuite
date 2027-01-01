"""Entry point: python -m paysuite.admin.main [global options] <group> <command> ...

Exit status: 0 done, 1 nothing found / nothing to do, 2 bad input, 3 refused (permission, a "no"
at a prompt, locked store).
"""

import argparse
import os
import sys

from paysuite.admin import VERSION, VERSION_DATE
from paysuite.admin import cmd_calendar
from paysuite.admin import cmd_costcentres
from paysuite.admin import cmd_export
from paysuite.admin import cmd_grades
from paysuite.admin import cmd_inspect
from paysuite.admin import cmd_maint
from paysuite.admin import cmd_payruns
from paysuite.admin import cmd_reruns
from paysuite.admin import cmd_sites
from paysuite.admin import cmd_users
from paysuite.admin import history as history_mod
from paysuite.admin.config import ConfigError, STYLES, load_config
from paysuite.admin.context import (AdminError, Context, EXIT_BAD, EXIT_REFUSED, parse_day)
from paysuite.admin.perms import PermissionDenied
from paysuite.admin.store import AdminStore, StoreError, StoreLocked

GROUP_MODULES = (cmd_sites, cmd_costcentres, cmd_grades, cmd_users, cmd_payruns, cmd_reruns, cmd_export,
                 cmd_inspect, cmd_calendar, cmd_maint)


# ---- 1.x compatibility ------------------------------------------------------------------------
# The 1.x releases had single-word commands; scheduled jobs on two office machines still use them,
# so they are rewritten to the group/command form before argparse sees them.  New commands do not
# get an old-style name.

OLD_COMMANDS = {
    "listsites": ["sites", "list"],
    "showsite": ["sites", "show"],
    "listgrades": ["grades", "list"],
    "listusers": ["users", "list"],
    "adduser": ["users", "add"],
    "listruns": ["payruns", "list"],
    "newrun": ["payruns", "plan"],
    "lockrun": ["payruns", "lock"],
    "rerun": ["reruns", "request"],
    "dumpsites": ["export", "run", "sites"],
    "ytdfiles": ["inspect", "files"],
    "backup": ["maint", "backup"],
}

# options of the old tool that took a value and have since been renamed
OLD_OPTIONS = {
    "--login": "--user",
    "--hist": "--history",
    "--store": "--root",
}

# global options that take a value; needed to find where the command word is
VALUE_OPTIONS = ("--root", "--config", "--user", "--history", "--style", "--today", "--store",
                 "--login", "--hist")


def rewrite_old_argv(argv):
    """Return argv with old option names and old command words replaced. Anything that is not
    recognised is passed through untouched."""
    out = []
    i = 0
    seen_command = False
    while i < len(argv):
        word = argv[i]
        if not seen_command and word.startswith("-"):
            head, eq, tail = word.partition("=")
            head = OLD_OPTIONS.get(head, head)
            out.append(head + eq + tail)
            if not eq and head in VALUE_OPTIONS or (not eq and word in VALUE_OPTIONS):
                if i + 1 < len(argv):
                    out.append(argv[i + 1])
                    i += 1
            i += 1
            continue
        if not seen_command:
            seen_command = True
            new = OLD_COMMANDS.get(word)
            if new is not None:
                out.extend(new)
                i += 1
                continue
        out.append(word)
        i += 1
    return out


def old_name_for(group, command):
    """The 1.x spelling of a command, or None. Only used to print a hint."""
    target = [group, command]
    for old, new in OLD_COMMANDS.items():
        if new == target:
            return old
    return None


def build_parser():
    parser = argparse.ArgumentParser(
        prog="payadmin",
        description="Payroll team admin tool (paysuite %s)" % VERSION,
        epilog="Run 'payadmin <group> --help' for the commands in a group.")
    parser.add_argument("--root", help="store directory (default from config)")
    parser.add_argument("--config", help="config file")
    parser.add_argument("--user", help="login name to act as")
    parser.add_argument("--history", help="file to append the command history to")
    parser.add_argument("--style", choices=STYLES, help="table style")
    parser.add_argument("--today", help="pretend today is this date (YYYY-MM-DD)")
    parser.add_argument("--yes", dest="global_yes", action="store_true",
                        help="answer yes to every confirmation prompt")
    parser.add_argument("--version", action="version",
                        version="payadmin %s (%s)" % (VERSION, VERSION_DATE))
    sub = parser.add_subparsers(dest="group", metavar="group")
    sub.required = True
    for mod in GROUP_MODULES:
        mod.register(sub)
    return parser


def pick_user(args, cfg, environ):
    if args.user:
        return args.user.strip().lower()
    configured = cfg.get("session", "user")
    if configured:
        return configured.strip().lower()
    return (environ.get("USER") or environ.get("USERNAME") or "").strip().lower()


def make_context(args, environ, out, err):
    cfg = load_config(args.config, environ)
    if args.style:
        cfg.set("session", "style", args.style)
    root = args.root or cfg.get("store", "root")
    hist_path = args.history or cfg.get("history", "file")
    history = history_mod.HistoryLog(hist_path, cfg.getbool("history", "log_reads", False))
    today = None
    if args.today:
        today = parse_day(args.today)
        if today is None:
            raise AdminError("--today %r is not a date" % args.today)
    ctx = Context(AdminStore(root), cfg, pick_user(args, cfg, environ), history, out, err, today)
    ctx.style = cfg.get("session", "style")
    ctx.assume_yes = bool(args.global_yes)
    return ctx


def command_name(args):
    group = args.group
    if group == "cc":
        group = "costcentres"
    elif group == "runs":
        group = "payruns"
    elif group == "cal":
        group = "calendar"
    return "%s %s" % (group, getattr(args, "command", ""))


def run(argv, environ=None, out=None, err=None):
    """Run one command line; returns the exit status. ``argv`` excludes the program name."""
    environ = os.environ if environ is None else environ
    out = out or sys.stdout
    err = err or sys.stderr
    argv = rewrite_old_argv(list(argv))
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        ctx = make_context(args, environ, out, err)
    except (ConfigError, AdminError) as exc:
        err.write("error: %s\n" % exc)
        return EXIT_BAD
    name = command_name(args)
    reads = bool(getattr(args, "reads", False))
    arg_text = history_mod.argument_text(argv)
    outcome = history_mod.OK
    status = 0
    locked = False
    try:
        ctx.check(args.action)
        if not reads and args.action != "maint.unlock":
            ctx.store.acquire()
            locked = True
        status = args.func(args, ctx)
        if status == EXIT_REFUSED:
            outcome = history_mod.CANCELLED
        elif status:
            outcome = history_mod.FAILED
    except PermissionDenied as exc:
        err.write("denied: %s\n" % exc)
        outcome = history_mod.DENIED
        status = EXIT_REFUSED
    except StoreLocked as exc:
        err.write("error: %s\n" % exc)
        outcome = history_mod.FAILED
        status = EXIT_REFUSED
    except (AdminError, StoreError) as exc:
        err.write("error: %s\n" % exc)
        outcome = history_mod.FAILED
        status = getattr(exc, "status", EXIT_BAD)
    except EOFError:
        err.write("error: a question needed an answer but input ended (use --yes in scripts)\n")
        outcome = history_mod.CANCELLED
        status = EXIT_REFUSED
    finally:
        if locked:
            ctx.store.release()
    try:
        ctx.history.record(ctx.user, name, arg_text, outcome, read_only=reads)
    except OSError as exc:
        err.write("warning: history not written: %s\n" % exc)
    return status


def main():
    try:
        code = run(sys.argv[1:])
    except KeyboardInterrupt:
        sys.stderr.write("interrupted\n")
        code = 130
    sys.exit(code)


if __name__ == "__main__":
    main()
