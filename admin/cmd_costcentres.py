"""costcentres group.

Finance owns the codes (Annex C).  This group only lets us keep notes against them and mark what
finance has told us is closed.  Closing here does not change what the pay engine accepts -- that
comes from tables/cost_centres.py -- it is a reminder list for the clerks.

    costcentres list [--status open|closed|all] [--prefix 7]
    costcentres show CODE
    costcentres note CODE TEXT
    costcentres close CODE [--yes]
    costcentres reopen CODE
    costcentres unknown CODE...      check codes from a timesheet against the register
    costcentres diff FILE            compare finance's list (code,description) with the register
"""

from paysuite.admin import tablefmt
from paysuite.admin.context import (AdminError, EXIT_MISSING, EXIT_OK, EXIT_REFUSED, is_yes, need_text)
from paysuite.tables import cost_centres as cc_table

STATUSES = ("open", "closed", "all")


def register(sub):
    grp = sub.add_parser("costcentres", aliases=["cc"], help="cost centre register")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True

    p = gsub.add_parser("list")
    p.add_argument("--status", choices=STATUSES, default="open")
    p.add_argument("--prefix", default="")
    p.set_defaults(func=cc_list, action="costcentres.list", reads=True)

    p = gsub.add_parser("show")
    p.add_argument("code")
    p.set_defaults(func=cc_show, action="costcentres.show", reads=True)

    p = gsub.add_parser("note")
    p.add_argument("code")
    p.add_argument("text")
    p.set_defaults(func=cc_note, action="costcentres.note")

    p = gsub.add_parser("close")
    p.add_argument("code")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cc_close, action="costcentres.close")

    p = gsub.add_parser("reopen")
    p.add_argument("code")
    p.set_defaults(func=cc_reopen, action="costcentres.reopen")

    p = gsub.add_parser("unknown", help="which of these codes are not valid cost centres")
    p.add_argument("codes", nargs="+")
    p.set_defaults(func=cc_unknown, action="costcentres.list", reads=True)

    p = gsub.add_parser("diff", help="compare a finance export with the register")
    p.add_argument("file")
    p.set_defaults(func=cc_diff, action="costcentres.list", reads=True)


def _fetch(ctx, code):
    code = code.strip()
    reg = ctx.store.load("costcentres")
    if code not in reg:
        raise AdminError("cost centre %s is not in the register" % code, EXIT_MISSING)
    return reg[code]


def cc_list(args, ctx):
    reg = ctx.store.load("costcentres")
    rows = []
    for code in sorted(reg):
        rec = reg[code]
        if args.status != "all" and rec.get("status", "open") != args.status:
            continue
        if args.prefix and not code.startswith(args.prefix):
            continue
        rows.append((code, rec["name"], rec.get("status", "open"), tablefmt.clip(rec.get("note", ""), 30)))
    ctx.table(["Code", "Description", "Status", "Note"], rows)
    return EXIT_OK


def cc_show(args, ctx):
    rec = _fetch(ctx, args.code)
    pairs = [("Code", args.code.strip()), ("Description", rec["name"]), ("Status", rec.get("status", "open"))]
    if rec.get("owner"):
        pairs.append(("Owner", rec["owner"]))
    valid = cc_table.is_valid(args.code.strip())
    pairs.append(("Accepted by pay engine", tablefmt.yes_no(valid)))
    ctx.say_lines(tablefmt.key_value_block(pairs))
    if rec.get("note"):
        ctx.say("")
        ctx.say_lines(tablefmt.wrap(rec["note"], 72, "  "))
    return EXIT_OK


def cc_note(args, ctx):
    rec = _fetch(ctx, args.code)
    rec["note"] = need_text(args.text, "note", 240)
    ctx.store.touch("costcentres")
    ctx.store.flush()
    ctx.say("note saved on %s" % args.code.strip())
    return EXIT_OK


def cc_close(args, ctx):
    rec = _fetch(ctx, args.code)
    code = args.code.strip()
    if rec.get("status") == "closed":
        ctx.say("%s is already closed" % code)
        return EXIT_MISSING
    if cc_table.is_valid(code):
        ctx.warn("%s is still valid in Annex C; the pay engine will keep accepting it" % code)
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Mark %s (%s) closed? [y/N] " % (code, rec["name"]))
        if not is_yes(answer):
            ctx.say("left open")
            return EXIT_REFUSED
    rec["status"] = "closed"
    ctx.store.touch("costcentres")
    ctx.store.flush()
    ctx.say("%s marked closed" % code)
    return EXIT_OK


def cc_reopen(args, ctx):
    rec = _fetch(ctx, args.code)
    if rec.get("status") != "closed":
        ctx.say("%s is not closed" % args.code.strip())
        return EXIT_MISSING
    rec["status"] = "open"
    ctx.store.touch("costcentres")
    ctx.store.flush()
    ctx.say("%s reopened" % args.code.strip())
    return EXIT_OK


def cc_unknown(args, ctx):
    bad = []
    for code in args.codes:
        code = code.strip()
        if cc_table.is_valid(code):
            continue
        bad.append((code, cc_table.describe(code)))
    if not bad:
        ctx.say("all %s valid" % tablefmt.plural(len(args.codes), "code"))
        return EXIT_OK
    ctx.table(["Code", "What we know"], bad)
    return EXIT_MISSING


def cc_diff(args, ctx):
    """Finance mail a list now and then; this says what is new, gone or renamed. Report only."""
    theirs = {}
    try:
        with open(args.file, "r", encoding="utf-8") as handle:
            for number, raw in enumerate(handle, 1):
                raw = raw.strip()
                if not raw or raw.lower().startswith("code"):
                    continue
                code, _, name = raw.partition(",")
                code = code.strip()
                if not (len(code) == 4 and code.isdigit()):
                    ctx.warn("line %d: %r is not a four digit code" % (number, code))
                    continue
                theirs[code] = name.strip().strip('"')
    except OSError as exc:
        raise AdminError("cannot read %s: %s" % (args.file, exc), EXIT_MISSING)
    reg = ctx.store.load("costcentres")
    rows = []
    for code in sorted(set(theirs) | set(reg)):
        mine = reg.get(code)
        if mine is not None and mine.get("status") == "closed":
            mine = None
        if code in theirs and mine is None:
            rows.append((code, "new", theirs[code]))
        elif code not in theirs and mine is not None:
            rows.append((code, "gone", mine["name"]))
        elif code not in theirs or mine is None:
            continue
        elif theirs[code] != mine["name"]:
            rows.append((code, "renamed", "%s -> %s" % (mine["name"], theirs[code])))
    if not rows:
        ctx.say("register matches finance's list")
        return EXIT_OK
    ctx.table(["Code", "Change", "Detail"], rows)
    return EXIT_MISSING


def group_by_thousand(reg):
    """Codes bucketed by leading digit: the finance team reads the list that way."""
    out = {}
    for code in sorted(reg):
        out.setdefault(code[:1], []).append(code)
    return out
