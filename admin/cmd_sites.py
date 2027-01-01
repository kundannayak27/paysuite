"""sites group: the site register.

    sites list [--region R] [--all] [--sort code|name|allowance]
    sites show CODE
    sites add --code C --name N [--region R] [--allowance POUNDS]
    sites edit CODE [--name N] [--region R] [--allowance POUNDS] [--note T]
    sites retire CODE [--yes]
    sites unretire CODE
    sites allowances
    sites regions
    sites import FILE [--yes]        CSV with code,name,region,allowance
"""

from paysuite.admin import tablefmt
from paysuite.admin.context import (AdminError, EXIT_BAD, EXIT_MISSING, EXIT_OK, EXIT_REFUSED,
                                    is_yes, need_text)
from paysuite.admin.store import normalise_code
from paysuite.tables import sites as site_table

REGIONS = ("NORTH", "SCOTLAND", "MIDLANDS", "SOUTH WEST", "LONDON", "OTHER")

SORTS = ("code", "name", "allowance")


def register(sub):
    grp = sub.add_parser("sites", help="site register")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True

    p = gsub.add_parser("list", help="list sites")
    p.add_argument("--region", help="only this region")
    p.add_argument("--all", action="store_true", help="include retired sites")
    p.add_argument("--sort", choices=SORTS, default="code")
    p.set_defaults(func=do_list, action="sites.list", reads=True)

    p = gsub.add_parser("show", help="one site in full")
    p.add_argument("code")
    p.set_defaults(func=do_show, action="sites.show", reads=True)

    p = gsub.add_parser("add", help="add a site")
    p.add_argument("--code", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--region", default="OTHER")
    p.add_argument("--allowance", default="0", help="location allowance, pounds per hour")
    p.set_defaults(func=do_add, action="sites.add")

    p = gsub.add_parser("edit", help="change a site")
    p.add_argument("code")
    p.add_argument("--name")
    p.add_argument("--region")
    p.add_argument("--allowance")
    p.add_argument("--note")
    p.set_defaults(func=do_edit, action="sites.edit")

    p = gsub.add_parser("retire", help="mark a site no longer in use")
    p.add_argument("code")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=do_retire, action="sites.retire")

    p = gsub.add_parser("unretire", help="bring a retired site back")
    p.add_argument("code")
    p.set_defaults(func=do_unretire, action="sites.retire")

    p = gsub.add_parser("allowances", help="sites that pay a location allowance")
    p.set_defaults(func=do_allowances, action="sites.list", reads=True)

    p = gsub.add_parser("regions", help="active sites by region")
    p.set_defaults(func=do_regions, action="sites.list", reads=True)

    p = gsub.add_parser("import", help="add sites from a CSV file")
    p.add_argument("file")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=do_import, action="sites.add")


def valid_site_code(code):
    if len(code) < 2 or len(code) > 6:
        return False
    for ch in code:
        if not (ch.isdigit() or ("A" <= ch <= "Z")):
            return False
    return True


def _get(ctx, code):
    code = normalise_code(code)
    sites = ctx.store.load("sites")
    if code not in sites:
        raise AdminError("no such site: %s" % code, EXIT_MISSING)
    return code, sites[code]


def _allowance_pence(text):
    pence = tablefmt.parse_money(text)
    if pence is None:
        raise AdminError("allowance %r is not an amount in pounds" % text)
    if pence > 500:
        raise AdminError("allowance over 5.00 an hour looks wrong; refusing")
    return pence


def do_list(args, ctx):
    sites = ctx.store.load("sites")
    rows = []
    for code in sites:
        rec = sites[code]
        if not args.all and not rec.get("active", True):
            continue
        if args.region and rec.get("region") != args.region.upper():
            continue
        rows.append((code, rec))
    if args.sort == "name":
        rows.sort(key=lambda r: (r[1]["name"], r[0]))
    elif args.sort == "allowance":
        rows.sort(key=lambda r: (-r[1].get("allowance", 0), r[0]))
    else:
        rows.sort(key=lambda r: r[0])
    out = []
    for code, rec in rows:
        out.append((code, rec["name"], rec.get("region", ""), tablefmt.money_text(rec.get("allowance", 0)),
                    "" if rec.get("active", True) else "retired"))
    ctx.table(["Code", "Name", "Region", "Allow/h", "State"], out, "lllrl")
    if ctx.style in ("plain", "grid"):
        ctx.say(tablefmt.plural(len(out), "site") + " listed")
    return EXIT_OK


def do_show(args, ctx):
    code, rec = _get(ctx, args.code)
    pairs = [
        ("Code", code),
        ("Name", rec["name"]),
        ("Region", rec.get("region", "")),
        ("Allowance", tablefmt.rate_text(rec.get("allowance", 0))),
        ("In use", tablefmt.yes_no(rec.get("active", True))),
    ]
    if rec.get("note"):
        pairs.append(("Note", rec["note"]))
    # the suite's own table is the one payroll actually reads; say so when we differ from it
    suite = site_table.allowance_for(code)
    if suite != rec.get("allowance", 0):
        pairs.append(("Suite table", "%s (differs from register)" % tablefmt.rate_text(suite)))
    ctx.say_lines(tablefmt.key_value_block(pairs))
    return EXIT_OK


def do_add(args, ctx):
    code = normalise_code(args.code)
    if not valid_site_code(code):
        raise AdminError("site code %r: 2-6 letters or digits" % args.code)
    sites = ctx.store.load("sites")
    if code in sites:
        raise AdminError("site %s already exists" % code)
    name = need_text(args.name, "name")
    region = args.region.upper()
    if region not in REGIONS:
        raise AdminError("region must be one of: %s" % ", ".join(REGIONS))
    pence = _allowance_pence(args.allowance)
    sites[code] = {"name": name, "region": region, "allowance": pence, "active": True, "note": ""}
    ctx.store.touch("sites")
    ctx.store.flush()
    ctx.say("added site %s (%s)" % (code, name))
    if pence:
        ctx.say("note: the pay engine reads its own allowance table; %s needs an entry there too" % code)
    return EXIT_OK


def do_edit(args, ctx):
    code, rec = _get(ctx, args.code)
    changed = []
    if args.name is not None:
        rec["name"] = need_text(args.name, "name")
        changed.append("name")
    if args.region is not None:
        region = args.region.upper()
        if region not in REGIONS:
            raise AdminError("region must be one of: %s" % ", ".join(REGIONS))
        rec["region"] = region
        changed.append("region")
    if args.allowance is not None:
        rec["allowance"] = _allowance_pence(args.allowance)
        changed.append("allowance")
    if args.note is not None:
        rec["note"] = need_text(args.note, "note", 200) if args.note.strip() else ""
        changed.append("note")
    if not changed:
        ctx.say("nothing to change")
        return EXIT_MISSING
    ctx.store.touch("sites")
    ctx.store.flush()
    ctx.say("site %s: changed %s" % (code, ", ".join(changed)))
    return EXIT_OK


def do_retire(args, ctx):
    code, rec = _get(ctx, args.code)
    if not rec.get("active", True):
        ctx.say("site %s is already retired" % code)
        return EXIT_MISSING
    runs = [r for r in ctx.store.load("payruns") if code in r.get("sites", []) and
            r.get("status") in ("planned", "open")]
    if runs:
        ids = ", ".join(r["id"] for r in runs)
        raise AdminError("site %s is named in live pay runs (%s); move them first" % (code, ids),
                         EXIT_REFUSED)
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Retire site %s (%s)? [y/N] " % (code, rec["name"]))
        if not is_yes(answer):
            ctx.say("not retired")
            return EXIT_REFUSED
    rec["active"] = False
    ctx.store.touch("sites")
    ctx.store.flush()
    ctx.say("site %s retired" % code)
    return EXIT_OK


def do_unretire(args, ctx):
    code, rec = _get(ctx, args.code)
    if rec.get("active", True):
        ctx.say("site %s is not retired" % code)
        return EXIT_MISSING
    rec["active"] = True
    ctx.store.touch("sites")
    ctx.store.flush()
    ctx.say("site %s is back in use" % code)
    return EXIT_OK


def do_allowances(args, ctx):
    sites = ctx.store.load("sites")
    rows = []
    for code in sorted(sites):
        rec = sites[code]
        if rec.get("allowance", 0) <= 0:
            continue
        rows.append((code, rec["name"], tablefmt.money_text(rec["allowance"]),
                     tablefmt.money_text(site_table.allowance_for(code))))
    ctx.table(["Code", "Name", "Register", "Suite"], rows, "llrr")
    return EXIT_OK


def do_regions(args, ctx):
    summary = region_summary(ctx.store.load("sites"))
    rows = []
    for region in REGIONS:
        codes = summary.get(region, [])
        if codes:
            rows.append((region, len(codes), " ".join(codes)))
    ctx.table(["Region", "Sites", "Codes"], rows, "lrl")
    return EXIT_OK


def read_site_csv(path):
    """Rows of (line number, code, name, region, allowance pence) and a list of problems."""
    good = []
    problems = []
    with open(path, "r", encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    for number, raw in enumerate(lines, 1):
        if number == 1 and raw.lower().startswith("code"):
            continue
        if not raw.strip():
            continue
        cells = [c.strip() for c in raw.split(",")]
        if len(cells) < 2:
            problems.append("line %d: need at least code and name" % number)
            continue
        code = cells[0].upper()
        if not valid_site_code(code):
            problems.append("line %d: bad site code %r" % (number, cells[0]))
            continue
        region = (cells[2] if len(cells) > 2 and cells[2] else "OTHER").upper()
        if region not in REGIONS:
            problems.append("line %d: unknown region %r" % (number, region))
            continue
        pence = tablefmt.parse_money(cells[3]) if len(cells) > 3 and cells[3] else 0
        if pence is None:
            problems.append("line %d: allowance %r" % (number, cells[3]))
            continue
        good.append((number, code, cells[1], region, pence))
    return good, problems


def do_import(args, ctx):
    try:
        good, problems = read_site_csv(args.file)
    except OSError as exc:
        raise AdminError("cannot read %s: %s" % (args.file, exc), EXIT_MISSING)
    for line in problems:
        ctx.warn(line)
    sites = ctx.store.load("sites")
    fresh = [row for row in good if row[1] not in sites]
    skipped = len(good) - len(fresh)
    if skipped:
        ctx.say("%s already in the register, left alone" % tablefmt.plural(skipped, "site"))
    if not fresh:
        ctx.say("nothing new to add")
        return EXIT_MISSING
    ctx.table(["Code", "Name", "Region", "Allow/h"],
              [(r[1], r[2], r[3], tablefmt.money_text(r[4])) for r in fresh], "lllr")
    if problems:
        raise AdminError("%s in %s; fix them and run it again" % (
            tablefmt.plural(len(problems), "bad line"), args.file), EXIT_BAD)
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Add these %d sites? [y/N] " % len(fresh))
        if not is_yes(answer):
            ctx.say("nothing added")
            return EXIT_REFUSED
    for _, code, name, region, pence in fresh:
        sites[code] = {"name": name, "region": region, "allowance": pence, "active": True, "note": ""}
    ctx.store.touch("sites")
    ctx.store.flush()
    ctx.say("%s added" % tablefmt.plural(len(fresh), "site"))
    return EXIT_OK


def region_summary(sites):
    """{region: [codes]} for active sites; used by maint status and the export."""
    out = {}
    for code in sorted(sites):
        rec = sites[code]
        if not rec.get("active", True):
            continue
        out.setdefault(rec.get("region", "OTHER"), []).append(code)
    return out


def bad_args(message):
    # kept for the 2019 wrapper scripts that imported it
    raise AdminError(message, EXIT_BAD)
