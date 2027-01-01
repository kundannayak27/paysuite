"""payruns group: pay run scheduling records.

A record says "this pay period will be run, for these sites, cut off on this day".  The tool does not
run payroll; the records are what the weekly meeting looks at and what 'reruns' hangs off.

A pay period is two pay weeks, Monday to the second Sunday.  Office convention (not in PS-27):
timesheets cut off on the Tuesday after the period ends, pay date is the Friday of that week.

State machine (anything else is refused):

    planned --open--> open --lock--> locked --paid--> paid
       |                |
       +----cancel------+      (a locked run cannot be cancelled, only re-run)

    payruns list [--status S] [--year Y]
    payruns show ID
    payruns plan --start YYYY-MM-DD [--sites A,B] [--note T]
    payruns calendar --from YYYY-MM-DD [--count N]
    payruns move ID --start YYYY-MM-DD
    payruns open ID | lock ID | paid ID
    payruns cancel ID [--yes]
    payruns wizard                    asks the questions, then plans the run
"""

from paysuite.admin import tablefmt
from paysuite.admin.context import (AdminError, EXIT_MISSING, EXIT_OK, EXIT_REFUSED, describe_day, is_yes,
                                    need_day, need_text, split_list)
from paysuite.core import dates

STATES = ("planned", "open", "locked", "paid", "cancelled")

TRANSITIONS = {
    ("planned", "open"): "open",
    ("open", "locked"): "lock",
    ("locked", "paid"): "paid",
    ("planned", "cancelled"): "cancel",
    ("open", "cancelled"): "cancel",
}

PERIOD_DAYS = 14
CUTOFF_AFTER_END = 2     # Tuesday
PAYDAY_AFTER_END = 5     # Friday


def register(sub):
    grp = sub.add_parser("payruns", aliases=["runs"], help="pay run schedule")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True

    p = gsub.add_parser("list")
    p.add_argument("--status", choices=STATES)
    p.add_argument("--year", type=int)
    p.set_defaults(func=run_list, action="payruns.list", reads=True)

    p = gsub.add_parser("show")
    p.add_argument("id")
    p.set_defaults(func=run_show, action="payruns.show", reads=True)

    p = gsub.add_parser("plan")
    p.add_argument("--start", required=True)
    p.add_argument("--sites", default="")
    p.add_argument("--note", default="")
    p.set_defaults(func=run_plan, action="payruns.plan")

    p = gsub.add_parser("calendar")
    p.add_argument("--from", dest="first", required=True)
    p.add_argument("--count", type=int, default=6)
    p.set_defaults(func=run_calendar, action="payruns.calendar", reads=True)

    p = gsub.add_parser("move")
    p.add_argument("id")
    p.add_argument("--start", required=True)
    p.set_defaults(func=run_move, action="payruns.move")

    for word, fn, act in (("open", run_open, "payruns.move"), ("lock", run_lock, "payruns.lock"),
                          ("paid", run_paid, "payruns.lock")):
        p = gsub.add_parser(word)
        p.add_argument("id")
        p.set_defaults(func=fn, action=act)

    p = gsub.add_parser("wizard")
    p.set_defaults(func=run_wizard, action="payruns.plan")

    p = gsub.add_parser("cancel")
    p.add_argument("id")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=run_cancel, action="payruns.cancel")


def period_end(start):
    return start + PERIOD_DAYS - 1


def cutoff_of(start):
    return period_end(start) + CUTOFF_AFTER_END


def payday_of(start):
    return period_end(start) + PAYDAY_AFTER_END


def make_id(start):
    """PR-<year of the period end>-<fortnight number>; fortnights counted from the first Monday of
    the year of the period end, 1-based."""
    end = period_end(start)
    year = int(dates.day_text(end)[:4])
    jan1 = _first_day_of_year(year)
    first_monday = dates.week_commencing(jan1)
    if first_monday < jan1:
        first_monday += 7
    number = (start - first_monday) // PERIOD_DAYS + 1
    if number < 0:
        number = 0       # a period that mostly sits in the old year gets number 00
    return "PR-%d-%02d" % (year, number)


def _first_day_of_year(year):
    stamp = dates.parse_stamp("%04d-01-01 00:00" % year)
    return dates.day_of(stamp)


def need_monday(text):
    day = need_day(text, "start")
    if dates.weekday(day) != 0:
        raise AdminError("%s is a %s; a pay period starts on a Monday" % (
            text, describe_day(day)[-3:]))
    return day


def _find(ctx, ident):
    runs = ctx.store.load("payruns")
    for rec in runs:
        if rec["id"] == ident.upper():
            return rec
    raise AdminError("no pay run %s" % ident, EXIT_MISSING)


def _overlapping(runs, start, skip=None):
    for rec in runs:
        if rec is skip or rec["status"] == "cancelled":
            continue
        if rec["start"] < start + PERIOD_DAYS and start < rec["start"] + PERIOD_DAYS:
            return rec
    return None


def run_list(args, ctx):
    runs = ctx.store.load("payruns")
    rows = []
    for rec in sorted(runs, key=lambda r: r["start"]):
        if args.status and rec["status"] != args.status:
            continue
        if args.year and not dates.day_text(period_end(rec["start"])).startswith("%d" % args.year):
            continue
        rows.append((rec["id"], dates.day_text(rec["start"]), dates.day_text(period_end(rec["start"])),
                     dates.day_text(payday_of(rec["start"])), rec["status"],
                     ",".join(rec.get("sites") or []) or "all"))
    ctx.table(["Id", "From", "To", "Pay date", "Status", "Sites"], rows)
    return EXIT_OK


def run_show(args, ctx):
    rec = _find(ctx, args.id)
    start = rec["start"]
    pairs = [
        ("Id", rec["id"]),
        ("Status", rec["status"]),
        ("Period", "%s to %s" % (describe_day(start), describe_day(period_end(start)))),
        ("Timesheet cut-off", describe_day(cutoff_of(start))),
        ("Pay date", describe_day(payday_of(start))),
        ("Sites", ", ".join(rec.get("sites") or []) or "all"),
    ]
    if rec.get("note"):
        pairs.append(("Note", rec["note"]))
    ctx.say_lines(tablefmt.key_value_block(pairs))
    trail = rec.get("trail", [])
    if trail:
        ctx.say("")
        ctx.say("  history")
        for item in trail:
            ctx.say("    %s  %-9s %s" % (item["on"], item["to"], item.get("by", "")))
    reruns = [r for r in ctx.store.load("reruns") if r["payrun"] == rec["id"]]
    if reruns:
        ctx.say("")
        ctx.say("  %s against this run" % tablefmt.plural(len(reruns), "re-run request"))
    return EXIT_OK


def run_plan(args, ctx):
    start = need_monday(args.start)
    runs = ctx.store.load("payruns")
    clash = _overlapping(runs, start)
    if clash is not None:
        raise AdminError("overlaps %s (%s)" % (clash["id"], dates.day_text(clash["start"])))
    sites = split_list(args.sites)
    known = ctx.store.load("sites")
    for code in sites:
        if code not in known:
            raise AdminError("site %s is not in the site register" % code)
    ident = make_id(start)
    if any(r["id"] == ident for r in runs):
        raise AdminError("id %s is taken (a cancelled run keeps its id)" % ident)
    rec = {"id": ident, "start": start, "status": "planned", "sites": sites,
           "note": need_text(args.note, "note", 200) if args.note else "",
           "trail": [{"on": dates.day_text(ctx.today_day()), "to": "planned", "by": ctx.user}]}
    runs.append(rec)
    ctx.store.touch("payruns")
    ctx.store.flush()
    ctx.say("planned %s: %s to %s, pay date %s" % (ident, dates.day_text(start),
                                                 dates.day_text(period_end(start)),
                                                 dates.day_text(payday_of(start))))
    return EXIT_OK


def run_calendar(args, ctx):
    start = need_monday(args.first)
    if args.count < 1 or args.count > 60:
        raise AdminError("count must be 1-60")
    runs = ctx.store.load("payruns")
    have = {}
    for rec in runs:
        have[rec["start"]] = rec["status"]
    rows = []
    for n in range(args.count):
        s = start + n * PERIOD_DAYS
        rows.append((make_id(s), dates.day_text(s), dates.day_text(period_end(s)),
                     dates.day_text(cutoff_of(s)), dates.day_text(payday_of(s)), have.get(s, "-")))
    ctx.table(["Id", "From", "To", "Cut-off", "Pay date", "Record"], rows)
    return EXIT_OK


def _step(ctx, rec, new_state):
    old = rec["status"]
    if (old, new_state) not in TRANSITIONS:
        raise AdminError("%s is %s; it cannot go to %s" % (rec["id"], old, new_state), EXIT_REFUSED)
    rec["status"] = new_state
    rec.setdefault("trail", []).append({"on": dates.day_text(ctx.today_day()), "to": new_state,
                                        "by": ctx.user})
    ctx.store.touch("payruns")
    ctx.store.flush()


def run_move(args, ctx):
    rec = _find(ctx, args.id)
    if rec["status"] not in ("planned", "open"):
        raise AdminError("%s is %s and cannot be moved" % (rec["id"], rec["status"]), EXIT_REFUSED)
    start = need_monday(args.start)
    runs = ctx.store.load("payruns")
    clash = _overlapping(runs, start, skip=rec)
    if clash is not None:
        raise AdminError("overlaps %s" % clash["id"])
    old = rec["start"]
    rec["start"] = start
    rec.setdefault("trail", []).append({"on": dates.day_text(ctx.today_day()),
                                        "to": "moved from %s" % dates.day_text(old), "by": ctx.user})
    ctx.store.touch("payruns")
    ctx.store.flush()
    ctx.say("%s now starts %s (id unchanged)" % (rec["id"], dates.day_text(start)))
    return EXIT_OK


def run_open(args, ctx):
    rec = _find(ctx, args.id)
    if rec["start"] > ctx.today_day() + PERIOD_DAYS:
        raise AdminError("%s is more than a fortnight away; opening it now looks like a typo" % rec["id"],
                         EXIT_REFUSED)
    _step(ctx, rec, "open")
    ctx.say("%s open for timesheets, cut-off %s" % (rec["id"], dates.day_text(cutoff_of(rec["start"]))))
    return EXIT_OK


def run_lock(args, ctx):
    rec = _find(ctx, args.id)
    if ctx.today_day() <= cutoff_of(rec["start"]) - 1 and rec["status"] == "open":
        ctx.warn("%s has not reached its cut-off (%s)" % (rec["id"], dates.day_text(cutoff_of(rec["start"]))))
    _step(ctx, rec, "locked")
    ctx.say("%s locked" % rec["id"])
    return EXIT_OK


def run_paid(args, ctx):
    rec = _find(ctx, args.id)
    _step(ctx, rec, "paid")
    ctx.say("%s marked paid" % rec["id"])
    return EXIT_OK


def run_cancel(args, ctx):
    rec = _find(ctx, args.id)
    if (rec["status"], "cancelled") not in TRANSITIONS:
        raise AdminError("%s is %s; only planned or open runs can be cancelled" % (rec["id"], rec["status"]),
                         EXIT_REFUSED)
    live = [r for r in ctx.store.load("reruns") if r["payrun"] == rec["id"] and
            r["status"] in ("pending", "approved")]
    if live:
        raise AdminError("%s has %s waiting" % (rec["id"], tablefmt.plural(len(live), "re-run request")),
                         EXIT_REFUSED)
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Cancel pay run %s (%s)? [y/N] " % (rec["id"], dates.day_text(rec["start"])))
        if not is_yes(answer):
            ctx.say("kept")
            return EXIT_REFUSED
    _step(ctx, rec, "cancelled")
    ctx.say("%s cancelled" % rec["id"])
    return EXIT_OK


def next_free_start(runs, after):
    """First Monday at or after ``after`` with no live run on it. Used by 'maint suggest'."""
    day = after + (7 - dates.weekday(after)) % 7
    while _overlapping(runs, day) is not None:
        day += PERIOD_DAYS
    return day


def run_wizard(args, ctx):
    """Question-and-answer version of 'plan' for the people who do not like option lists."""
    runs = ctx.store.load("payruns")
    suggestion = next_free_start(runs, ctx.today_day())
    ctx.say("Plan a pay run")
    ctx.say("(press return to take the answer in brackets, q to give up)")
    text = input("Start Monday [%s]: " % dates.day_text(suggestion)).strip()
    if text.lower() == "q":
        ctx.say("nothing planned")
        return EXIT_REFUSED
    start = need_monday(text) if text else suggestion
    clash = _overlapping(runs, start)
    if clash is not None:
        raise AdminError("overlaps %s" % clash["id"])
    text = input("Sites, comma separated [all]: ").strip()
    if text.lower() == "q":
        ctx.say("nothing planned")
        return EXIT_REFUSED
    sites = split_list(text)
    known = ctx.store.load("sites")
    for code in sites:
        if code not in known:
            raise AdminError("site %s is not in the site register" % code)
    note = input("Note []: ").strip()
    ident = make_id(start)
    ctx.say("")
    ctx.say("  %s  %s to %s  sites: %s" % (ident, dates.day_text(start), dates.day_text(period_end(start)),
                                           ", ".join(sites) or "all"))
    ctx.say("  cut-off %s, pay date %s" % (dates.day_text(cutoff_of(start)), dates.day_text(payday_of(start))))
    if not is_yes(input("Plan it? [y/N] ")):
        ctx.say("nothing planned")
        return EXIT_REFUSED
    if any(r["id"] == ident for r in runs):
        raise AdminError("id %s is taken" % ident)
    runs.append({"id": ident, "start": start, "status": "planned", "sites": sites,
                 "note": need_text(note, "note", 200) if note else "",
                 "trail": [{"on": dates.day_text(ctx.today_day()), "to": "planned", "by": ctx.user}]})
    ctx.store.touch("payruns")
    ctx.store.flush()
    ctx.say("planned %s" % ident)
    return EXIT_OK
