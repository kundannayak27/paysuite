"""maint, history and config groups: keeping the tool itself tidy.

    maint status
    maint check [--only users,sites,...]
    maint init [--yes]                 write every register file from the suite's tables
    maint backup
    maint backups
    maint restore NAME GENERATION [--yes]
    maint unlock [--yes]
    maint purge-reruns --older-than DAYS [--yes]
    maint suggest                      next free pay period start
    maint import-old-conf FILE --out FILE
    history show [--user U] [--command C] [--outcome O] [--since DATE] [--last N]
    history stats
    history trim --keep N [--yes]
    config show
    config write PATH
"""

import os

from paysuite.admin import checks
from paysuite.admin import config as config_mod
from paysuite.admin import history as history_mod
from paysuite.admin import store as store_mod
from paysuite.admin import tablefmt
from paysuite.admin.cmd_payruns import next_free_start, make_id
from paysuite.admin.context import (AdminError, EXIT_MISSING, EXIT_OK, EXIT_REFUSED, describe_day, is_yes)
from paysuite.core import dates


def register(sub):
    grp = sub.add_parser("maint", help="maintenance tasks")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True

    p = gsub.add_parser("status")
    p.set_defaults(func=m_status, action="maint.status", reads=True)

    p = gsub.add_parser("check")
    p.add_argument("--only", default="")
    p.set_defaults(func=m_check, action="maint.check", reads=True)

    p = gsub.add_parser("init")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=m_init, action="maint.init")

    p = gsub.add_parser("backup")
    p.set_defaults(func=m_backup, action="maint.backup")

    p = gsub.add_parser("backups")
    p.set_defaults(func=m_backups, action="maint.status", reads=True)

    p = gsub.add_parser("restore")
    p.add_argument("name", choices=store_mod.NAMES)
    p.add_argument("generation", type=int)
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=m_restore, action="maint.restore")

    p = gsub.add_parser("unlock")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=m_unlock, action="maint.unlock")

    p = gsub.add_parser("purge-reruns")
    p.add_argument("--older-than", type=int, required=True, dest="days")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=m_purge, action="maint.purge")

    p = gsub.add_parser("suggest")
    p.set_defaults(func=m_suggest, action="maint.status", reads=True)

    p = gsub.add_parser("import-old-conf")
    p.add_argument("file")
    p.add_argument("--out", required=True)
    p.set_defaults(func=m_import_old, action="maint.import")

    hgrp = sub.add_parser("history", help="the command history log")
    hsub = hgrp.add_subparsers(dest="command", metavar="command")
    hsub.required = True

    p = hsub.add_parser("show")
    p.add_argument("--user", dest="who")
    p.add_argument("--command", dest="cmd")
    p.add_argument("--outcome", choices=history_mod.OUTCOMES)
    p.add_argument("--since")
    p.add_argument("--last", type=int, default=20)
    p.set_defaults(func=h_show, action="history.show", reads=True)

    p = hsub.add_parser("stats")
    p.set_defaults(func=h_stats, action="history.stats", reads=True)

    p = hsub.add_parser("trim")
    p.add_argument("--keep", type=int, required=True)
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=h_trim, action="history.trim")

    cgrp = sub.add_parser("config", help="effective settings")
    csub = cgrp.add_subparsers(dest="command", metavar="command")
    csub.required = True
    p = csub.add_parser("show")
    p.set_defaults(func=c_show, action="config.show", reads=True)
    p = csub.add_parser("write")
    p.add_argument("path")
    p.set_defaults(func=c_write, action="config.write")


# ---------------------------------------------------------------------------------------------
# maint
# ---------------------------------------------------------------------------------------------

def m_status(args, ctx):
    store = ctx.store
    ctx.say("store: %s%s" % (store.root, "" if store.exists() else "  (does not exist yet)"))
    if store.is_locked():
        ctx.say("LOCKED -- a previous run may have died; see 'maint unlock'")
    rows = []
    for name, count, on_disk in store_mod.summary_counts(store):
        rows.append((name, count, "file" if on_disk else "from suite tables"))
    ctx.table(["Register", "Records", "Source"], rows, "lrl")
    found = checks.run_all(store)
    errors, warns = checks.count_levels(found)
    ctx.say("")
    ctx.say("checks: %s, %s" % (tablefmt.plural(errors, "error"), tablefmt.plural(warns, "warning")))
    files = store.ytd_files()
    ctx.say("year-to-date files: %s" % (", ".join(label for label, _ in files) or "none"))
    return EXIT_OK


def m_check(args, ctx):
    only = [w.strip() for w in args.only.split(",") if w.strip()]
    known = [name for name, _ in checks.CHECKS]
    for word in only:
        if word not in known:
            raise AdminError("unknown check %r (have: %s)" % (word, ", ".join(known)))
    found = checks.run_all(ctx.store, only or None)
    if not found:
        ctx.say("all checks clean")
        return EXIT_OK
    rows = [(level.upper(), name, text) for name, level, text in found]
    rows.sort(key=lambda r: (0 if r[0] == "ERROR" else 1, r[1], r[2]))
    ctx.table(["Level", "Check", "Finding"], rows)
    errors, warns = checks.count_levels(found)
    ctx.say("%s, %s" % (tablefmt.plural(errors, "error"), tablefmt.plural(warns, "warning")))
    return EXIT_MISSING if errors else EXIT_OK


def m_init(args, ctx):
    store = ctx.store
    existing = [n for n in store_mod.NAMES if store.has_file(n)]
    if existing:
        ctx.say("already on disk: %s" % ", ".join(existing))
    todo = [n for n in store_mod.NAMES if n not in existing]
    if not todo:
        ctx.say("nothing to write")
        return EXIT_MISSING
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Write %s into %s? [y/N] " % (", ".join(todo), store.root))
        if not is_yes(answer):
            ctx.say("nothing written")
            return EXIT_REFUSED
    for name in todo:
        store.load(name)
        store.touch(name)
    written = store.flush()
    ctx.say("wrote %s" % ", ".join(written))
    return EXIT_OK


def m_backup(args, ctx):
    keep = ctx.config.getint("store", "backup_keep", 5)
    if keep < 1:
        raise AdminError("[store] backup_keep must be at least 1")
    copied = ctx.store.backup(keep)
    if not copied:
        ctx.say("no register files on disk, nothing backed up")
        return EXIT_MISSING
    ctx.say("backed up %s (keeping %d generations)" % (", ".join(copied), keep))
    return EXIT_OK


def m_backups(args, ctx):
    rows = [(name, size) for name, size in ctx.store.list_backups()]
    ctx.table(["File", "Bytes"], rows, "lr")
    return EXIT_OK


def m_restore(args, ctx):
    if args.generation < 1:
        raise AdminError("generation counts from 1 (newest)")
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Replace %s with backup generation %d? [y/N] " % (args.name, args.generation))
        if not is_yes(answer):
            ctx.say("not restored")
            return EXIT_REFUSED
    try:
        ctx.store.restore(args.name, args.generation)
    except store_mod.StoreError as exc:
        raise AdminError(str(exc), EXIT_MISSING)
    ctx.say("%s restored from generation %d" % (args.name, args.generation))
    return EXIT_OK


def m_unlock(args, ctx):
    if not ctx.store.is_locked():
        ctx.say("store is not locked")
        return EXIT_MISSING
    if not args.yes:
        answer = input("Remove the store lock? Only do this if nobody else is running the tool. [y/N] ")
        if not is_yes(answer):
            ctx.say("lock left in place")
            return EXIT_REFUSED
    ctx.store.force_unlock()
    ctx.say("lock removed")
    return EXIT_OK


def m_purge(args, ctx):
    if args.days < 30:
        raise AdminError("refusing to purge anything younger than 30 days")
    cutoff = ctx.today_day() - args.days
    reruns = ctx.store.load("reruns")
    doomed = []
    for rec in reruns:
        if rec["status"] not in ("done", "rejected", "withdrawn"):
            continue
        stamp = dates.parse_stamp(rec["requested"] + " 00:00")
        if stamp is not None and dates.day_of(stamp) < cutoff:
            doomed.append(rec)
    if not doomed:
        ctx.say("nothing that old")
        return EXIT_MISSING
    ctx.say("%s would go: %s" % (tablefmt.plural(len(doomed), "request"),
                                 ", ".join(str(r["id"]) for r in doomed[:15])))
    limit = ctx.config.getint("safety", "max_bulk", 25)
    if len(doomed) > limit and not args.yes:
        raise AdminError("more than %d at once; pass --yes to confirm" % limit, EXIT_REFUSED)
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Delete them for good? [y/N] ")
        if not is_yes(answer):
            ctx.say("kept")
            return EXIT_REFUSED
    keep = [r for r in reruns if r not in doomed]
    reruns[:] = keep
    ctx.store.touch("reruns")
    ctx.store.flush()
    ctx.say("%s removed" % tablefmt.plural(len(doomed), "request"))
    return EXIT_OK


def m_suggest(args, ctx):
    runs = ctx.store.load("payruns")
    start = next_free_start(runs, ctx.today_day())
    ctx.say("next free period starts %s (would be %s)" % (describe_day(start), make_id(start)))
    return EXIT_OK


def m_import_old(args, ctx):
    if not os.path.isfile(args.file):
        raise AdminError("no such file: %s" % args.file, EXIT_MISSING)
    found = config_mod.read_old_style(args.file)
    if not found:
        ctx.say("%s has no settings we recognise" % args.file)
        return EXIT_MISSING
    cfg = config_mod.load_config(None, environ={})
    config_mod.apply_old_style(cfg, found)
    config_mod.write_config(cfg, args.out)
    ctx.say("%s settings carried over, written to %s" % (len(found), args.out))
    return EXIT_OK


# ---------------------------------------------------------------------------------------------
# history
# ---------------------------------------------------------------------------------------------

def _history_path(ctx):
    path = ctx.history.path
    if not path:
        raise AdminError("no history file configured ([history] file or --history)")
    return path


def h_show(args, ctx):
    entries = history_mod.read_entries(_history_path(ctx))
    entries = history_mod.filter_entries(entries, args.who, args.cmd, args.outcome, args.since)
    entries = history_mod.tail(entries, args.last)
    rows = [(e["when"], e["user"], e["command"], tablefmt.clip(e["args"], 40), e["outcome"]) for e in entries]
    ctx.table(["When", "User", "Command", "Arguments", "Result"], rows)
    return EXIT_OK


def h_stats(args, ctx):
    entries = history_mod.read_entries(_history_path(ctx))
    if not entries:
        ctx.say("history is empty")
        return EXIT_MISSING
    ctx.say("%s, %s to %s" % (tablefmt.plural(len(entries), "entry", "entries"),
                              entries[0]["when"][:10], entries[-1]["when"][:10]))
    ctx.say("")
    ctx.table(["User", "Commands"], history_mod.per_user_counts(entries), "lr")
    ctx.say("")
    ctx.table(["Group", "Commands"], history_mod.per_command_counts(entries), "lr")
    counts = history_mod.outcome_counts(entries)
    ctx.say("")
    ctx.say("results: " + ", ".join("%s %d" % (k, counts[k]) for k in history_mod.OUTCOMES))
    day = history_mod.busiest_day(entries)
    if day:
        ctx.say("busiest day: %s (%d commands)" % day)
    failure = history_mod.last_failure(entries)
    if failure:
        ctx.say("")
        ctx.say("last failure: %s %s %s (%s)" % (failure["when"], failure["user"], failure["command"],
                                                 failure["outcome"]))
    return EXIT_OK


def h_trim(args, ctx):
    path = _history_path(ctx)
    if args.keep < 100:
        raise AdminError("keep at least 100 lines")
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Cut %s down to its last %d lines? [y/N] " % (path, args.keep))
        if not is_yes(answer):
            ctx.say("history left alone")
            return EXIT_REFUSED
    dropped = history_mod.trim(path, args.keep)
    ctx.say("%s dropped" % tablefmt.plural(dropped, "line"))
    return EXIT_OK


# ---------------------------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------------------------

def c_show(args, ctx):
    ctx.say("config file: %s" % (ctx.config.source or "(none, defaults only)"))
    ctx.say("")
    ctx.say(config_mod.render_config(ctx.config).rstrip())
    return EXIT_OK


def c_write(args, ctx):
    if os.path.exists(args.path):
        raise AdminError("%s already exists; remove it first" % args.path)
    config_mod.write_config(ctx.config, args.path)
    ctx.say("settings written to %s" % args.path)
    return EXIT_OK
