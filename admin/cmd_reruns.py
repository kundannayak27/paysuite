"""reruns group: requests to run a pay period again.

A clerk raises a request against a locked or paid pay run (optionally for one employee); a supervisor
approves or rejects it.  Nobody approves their own request, administrators included.  An approved
request stays on the list until somebody records it done once the re-run has happened.

    reruns request RUN --reason TEXT [--employee E1234] [--category C]
    reruns list [--status S] [--run RUN] [--mine]
    reruns show N
    reruns approve N
    reruns reject N --reason TEXT
    reruns withdraw N
    reruns done N
    reruns summary
    reruns aging [--days N]           pending requests older than N days (default 5)
"""

from paysuite.admin import tablefmt
from paysuite.admin.context import (AdminError, EXIT_MISSING, EXIT_OK, EXIT_REFUSED, need_text)
from paysuite.admin.store import find_by, next_serial
from paysuite.core import dates

STATUSES = ("pending", "approved", "rejected", "withdrawn", "done")

CATEGORIES = {
    "grade": "wrong grade or rate",
    "site": "wrong site or cost centre",
    "hours": "hours missing or wrong",
    "holiday": "public holiday treatment",
    "deduction": "pension, tax or NI",
    "late": "late timesheet accepted after cut-off",
    "other": "something else (say what)",
}

MAX_PENDING_EACH = 3


def register(sub):
    grp = sub.add_parser("reruns", help="re-run requests")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True

    p = gsub.add_parser("request")
    p.add_argument("run")
    p.add_argument("--reason", required=True)
    p.add_argument("--employee")
    p.add_argument("--category", choices=sorted(CATEGORIES), default="other")
    p.set_defaults(func=rr_request, action="reruns.request")

    p = gsub.add_parser("list")
    p.add_argument("--status", choices=STATUSES)
    p.add_argument("--run")
    p.add_argument("--mine", action="store_true")
    p.set_defaults(func=rr_list, action="reruns.list", reads=True)

    p = gsub.add_parser("show")
    p.add_argument("number", type=int)
    p.set_defaults(func=rr_show, action="reruns.show", reads=True)

    p = gsub.add_parser("approve")
    p.add_argument("number", type=int)
    p.set_defaults(func=rr_approve, action="reruns.approve")

    p = gsub.add_parser("reject")
    p.add_argument("number", type=int)
    p.add_argument("--reason", required=True)
    p.set_defaults(func=rr_reject, action="reruns.reject")

    p = gsub.add_parser("withdraw")
    p.add_argument("number", type=int)
    p.set_defaults(func=rr_withdraw, action="reruns.withdraw")

    p = gsub.add_parser("done")
    p.add_argument("number", type=int)
    p.set_defaults(func=rr_done, action="reruns.approve")

    p = gsub.add_parser("summary")
    p.set_defaults(func=rr_summary, action="reruns.list", reads=True)

    p = gsub.add_parser("aging")
    p.add_argument("--days", type=int, default=5)
    p.set_defaults(func=rr_aging, action="reruns.list", reads=True)


def staff_number_ok(text):
    """E + 4 to 6 digits."""
    if len(text) < 5 or len(text) > 7 or text[0] != "E":
        return False
    return text[1:].isdigit()


def is_agency_number(text):
    """Agency staff numbers start E9, except the E973 block which is direct staff."""
    if not text.startswith("E9"):
        return False
    if text.startswith("E973"):
        return False
    return True


def _get(ctx, number):
    rec = find_by(ctx.store.load("reruns"), "id", number)
    if rec is None:
        raise AdminError("no re-run request %d" % number, EXIT_MISSING)
    return rec


def _stamp_event(ctx, rec, what):
    rec.setdefault("events", []).append({"on": dates.day_text(ctx.today_day()), "what": what,
                                         "by": ctx.user})


def _save(ctx):
    ctx.store.touch("reruns")
    ctx.store.flush()


def rr_request(args, ctx):
    run_id = args.run.upper()
    run = find_by(ctx.store.load("payruns"), "id", run_id)
    if run is None:
        raise AdminError("no pay run %s" % run_id, EXIT_MISSING)
    if run["status"] not in ("locked", "paid"):
        raise AdminError("%s is %s; only locked or paid runs can be re-run" % (run_id, run["status"]),
                         EXIT_REFUSED)
    reason = need_text(args.reason, "reason", 240)
    emp = None
    if args.employee:
        emp = args.employee.strip().upper()
        if not staff_number_ok(emp):
            raise AdminError("%r is not a staff number (E and 4-6 digits)" % args.employee)
    reruns = ctx.store.load("reruns")
    mine = [r for r in reruns if r["requested_by"] == ctx.user and r["status"] == "pending"]
    if len(mine) >= MAX_PENDING_EACH:
        raise AdminError("you already have %d pending requests" % len(mine), EXIT_REFUSED)
    for r in reruns:
        if r["payrun"] == run_id and r.get("employee") == emp and r["status"] in ("pending", "approved") \
                and r["category"] == args.category:
            raise AdminError("request %d already covers that" % r["id"])
    rec = {"id": next_serial(reruns), "payrun": run_id, "employee": emp, "category": args.category,
           "reason": reason, "requested_by": ctx.user, "requested": dates.day_text(ctx.today_day()),
           "status": "pending", "events": []}
    _stamp_event(ctx, rec, "requested")
    reruns.append(rec)
    _save(ctx)
    ctx.say("request %d raised against %s" % (rec["id"], run_id))
    if emp and is_agency_number(emp):
        ctx.say("note: %s is agency staff; agency pay is plain time, mention it if hours are the issue" % emp)
    return EXIT_OK


def rr_list(args, ctx):
    reruns = ctx.store.load("reruns")
    rows = []
    for rec in sorted(reruns, key=lambda r: r["id"]):
        if args.status and rec["status"] != args.status:
            continue
        if args.run and rec["payrun"] != args.run.upper():
            continue
        if args.mine and rec["requested_by"] != ctx.user:
            continue
        rows.append((rec["id"], rec["payrun"], rec.get("employee") or "all", rec["category"],
                     rec["requested_by"], rec["status"]))
    ctx.table(["No", "Run", "Employee", "Category", "By", "Status"], rows, "rlllll")
    return EXIT_OK


def rr_show(args, ctx):
    rec = _get(ctx, args.number)
    pairs = [
        ("Request", str(rec["id"])),
        ("Pay run", rec["payrun"]),
        ("Employee", rec.get("employee") or "whole run"),
        ("Category", "%s (%s)" % (rec["category"], CATEGORIES.get(rec["category"], "?"))),
        ("Raised", "%s by %s" % (rec["requested"], rec["requested_by"])),
        ("Status", rec["status"]),
    ]
    ctx.say_lines(tablefmt.key_value_block(pairs))
    ctx.say("")
    ctx.say_lines(tablefmt.wrap("Reason: " + rec["reason"], 72, "  "))
    if rec.get("decision_note"):
        ctx.say_lines(tablefmt.wrap("Decision: " + rec["decision_note"], 72, "  "))
    for ev in rec.get("events", []):
        ctx.say("  %s  %-10s %s" % (ev["on"], ev["what"], ev["by"]))
    return EXIT_OK


def rr_approve(args, ctx):
    rec = _get(ctx, args.number)
    if rec["status"] != "pending":
        raise AdminError("request %d is %s" % (rec["id"], rec["status"]), EXIT_REFUSED)
    if rec["requested_by"] == ctx.user:
        raise AdminError("you cannot approve your own request", EXIT_REFUSED)
    run = find_by(ctx.store.load("payruns"), "id", rec["payrun"])
    if run is None or run["status"] not in ("locked", "paid"):
        raise AdminError("%s is no longer in a state that can be re-run" % rec["payrun"], EXIT_REFUSED)
    rec["status"] = "approved"
    _stamp_event(ctx, rec, "approved")
    _save(ctx)
    ctx.say("request %d approved" % rec["id"])
    return EXIT_OK


def rr_reject(args, ctx):
    rec = _get(ctx, args.number)
    if rec["status"] != "pending":
        raise AdminError("request %d is %s" % (rec["id"], rec["status"]), EXIT_REFUSED)
    rec["decision_note"] = need_text(args.reason, "reason", 240)
    rec["status"] = "rejected"
    _stamp_event(ctx, rec, "rejected")
    _save(ctx)
    ctx.say("request %d rejected" % rec["id"])
    return EXIT_OK


def rr_withdraw(args, ctx):
    rec = _get(ctx, args.number)
    if rec["requested_by"] != ctx.user and ctx.role() != "payroll_admin":
        raise AdminError("only %s (or an administrator) can withdraw request %d" % (
            rec["requested_by"], rec["id"]), EXIT_REFUSED)
    if rec["status"] not in ("pending", "approved"):
        raise AdminError("request %d is %s" % (rec["id"], rec["status"]), EXIT_REFUSED)
    rec["status"] = "withdrawn"
    _stamp_event(ctx, rec, "withdrawn")
    _save(ctx)
    ctx.say("request %d withdrawn" % rec["id"])
    return EXIT_OK


def rr_done(args, ctx):
    rec = _get(ctx, args.number)
    if rec["status"] != "approved":
        raise AdminError("request %d is %s; only approved requests can be closed as done" % (
            rec["id"], rec["status"]), EXIT_REFUSED)
    rec["status"] = "done"
    _stamp_event(ctx, rec, "done")
    _save(ctx)
    ctx.say("request %d done" % rec["id"])
    return EXIT_OK


def rr_summary(args, ctx):
    reruns = ctx.store.load("reruns")
    by_status = {}
    by_cat = {}
    for rec in reruns:
        by_status[rec["status"]] = by_status.get(rec["status"], 0) + 1
        by_cat[rec["category"]] = by_cat.get(rec["category"], 0) + 1
    rows = [(s, by_status.get(s, 0)) for s in STATUSES]
    ctx.table(["Status", "Count"], rows, "lr")
    ctx.say("")
    rows = [(c, CATEGORIES.get(c, "?"), by_cat[c]) for c in sorted(by_cat, key=lambda k: (-by_cat[k], k))]
    ctx.table(["Category", "Meaning", "Count"], rows, "llr")
    return EXIT_OK


def rr_aging(args, ctx):
    """Pending requests nobody has decided on. The Monday meeting reads this."""
    today = ctx.today_day()
    rows = []
    for rec in ctx.store.load("reruns"):
        if rec["status"] != "pending":
            continue
        stamp = dates.parse_stamp(rec["requested"] + " 00:00")
        if stamp is None:
            continue
        age = today - dates.day_of(stamp)
        if age >= args.days:
            rows.append((age, rec["id"], rec["payrun"], rec["requested_by"], rec["category"]))
    rows.sort(reverse=True)
    if not rows:
        ctx.say("nothing pending for %d days or more" % args.days)
        return EXIT_OK
    ctx.table(["Days", "No", "Run", "By", "Category"], rows, "rrlll")
    return EXIT_MISSING
