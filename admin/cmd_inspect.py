"""inspect group: look inside the store's year-to-date files.

A YTD file is ytd/ytd_<taxyear>.csv, for example ytd_2023-24.csv, one row per employee:

    employee,gross,pension,tax,ni,periods
    E10432,812340,40617,121800,71200,22

Money is whole pence.  'periods' is how many pay periods the employee has been paid in the year.
These files are written by the year-end job, not by this tool; we only read them.

    inspect files
    inspect show YEAR [--top N] [--agency|--direct]
    inspect employee E1234 [--year Y]
    inspect check YEAR
    inspect totals YEAR
    inspect compare YEAR_A YEAR_B
    inspect bands YEAR [--width POUNDS]
"""

import os

from paysuite.admin import tablefmt
from paysuite.admin.context import AdminError, EXIT_MISSING, EXIT_OK
from paysuite.admin.cmd_reruns import is_agency_number, staff_number_ok

HEADER = ["employee", "gross", "pension", "tax", "ni", "periods"]

MAX_PERIODS = 27   # 26 fortnights plus a year with a 53rd week
PENSION_RATE_NOTE = "5% over the 240.00 band"


def register(sub):
    grp = sub.add_parser("inspect", help="year-to-date files")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True

    p = gsub.add_parser("files")
    p.set_defaults(func=i_files, action="inspect.files", reads=True)

    p = gsub.add_parser("show")
    p.add_argument("year")
    p.add_argument("--top", type=int, default=0, help="only the N highest gross")
    kind = p.add_mutually_exclusive_group()
    kind.add_argument("--agency", action="store_true")
    kind.add_argument("--direct", action="store_true")
    p.set_defaults(func=i_show, action="inspect.show", reads=True)

    p = gsub.add_parser("employee")
    p.add_argument("staff")
    p.add_argument("--year")
    p.set_defaults(func=i_employee, action="inspect.employee", reads=True)

    p = gsub.add_parser("check")
    p.add_argument("year")
    p.set_defaults(func=i_check, action="inspect.check", reads=True)

    p = gsub.add_parser("totals")
    p.add_argument("year")
    p.set_defaults(func=i_totals, action="inspect.totals", reads=True)

    p = gsub.add_parser("compare")
    p.add_argument("year_a")
    p.add_argument("year_b")
    p.set_defaults(func=i_compare, action="inspect.compare", reads=True)

    p = gsub.add_parser("bands")
    p.add_argument("year")
    p.add_argument("--width", type=int, default=5000, help="band width in pounds")
    p.set_defaults(func=i_bands, action="inspect.bands", reads=True)


def ytd_path(ctx, year):
    """Path of the file for a tax year, raising AdminError if there is none."""
    for label, path in ctx.store.ytd_files():
        if label == year:
            return path
    known = ", ".join(label for label, _ in ctx.store.ytd_files()) or "none"
    raise AdminError("no year-to-date file for %s (have: %s)" % (year, known), EXIT_MISSING)


def read_ytd(path):
    """Returns (rows, problems).  rows are dicts with int money fields; a bad line becomes a problem
    string 'line N: ...' and is left out of rows."""
    rows = []
    problems = []
    with open(path, "r", encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    if not lines:
        return rows, ["file is empty"]
    head = [c.strip().lower() for c in lines[0].split(",")]
    if head != HEADER:
        problems.append("line 1: header is %s, expected %s" % (",".join(head), ",".join(HEADER)))
        return rows, problems
    for number, raw in enumerate(lines[1:], 2):
        if not raw.strip():
            continue
        cells = [c.strip() for c in raw.split(",")]
        if len(cells) != len(HEADER):
            problems.append("line %d: %d fields" % (number, len(cells)))
            continue
        rec = {"employee": cells[0]}
        bad = False
        for key, text in zip(HEADER[1:], cells[1:]):
            if not text.isdigit():
                problems.append("line %d: %s %r is not a whole number" % (number, key, text))
                bad = True
                break
            rec[key] = int(text)
        if not bad:
            rows.append(rec)
    return rows, problems


def totals_of(rows):
    tot = {"gross": 0, "pension": 0, "tax": 0, "ni": 0, "employees": len(rows)}
    for rec in rows:
        for key in ("gross", "pension", "tax", "ni"):
            tot[key] += rec[key]
    tot["net"] = tot["gross"] - tot["pension"] - tot["tax"] - tot["ni"]
    return tot


def _load(ctx, year):
    path = ytd_path(ctx, year)
    rows, problems = read_ytd(path)
    if problems:
        ctx.warn("%s: %s" % (os.path.basename(path), tablefmt.plural(len(problems), "problem")))
    return rows, problems, path


def i_files(args, ctx):
    found = ctx.store.ytd_files()
    rows = []
    for label, path in found:
        data, problems = read_ytd(path)
        rows.append((label, len(data), os.path.getsize(path), "ok" if not problems else
                     tablefmt.plural(len(problems), "problem")))
    ctx.table(["Tax year", "Employees", "Bytes", "State"], rows, "lrrl")
    return EXIT_OK if rows else EXIT_MISSING


def i_show(args, ctx):
    rows, _, _ = _load(ctx, args.year)
    if args.agency:
        rows = [r for r in rows if is_agency_number(r["employee"])]
    elif args.direct:
        rows = [r for r in rows if not is_agency_number(r["employee"])]
    rows = sorted(rows, key=lambda r: (-r["gross"], r["employee"]) if args.top else (r["employee"],))
    if args.top:
        rows = rows[:args.top]
    out = []
    for r in rows:
        out.append((r["employee"], tablefmt.money_text(r["gross"]), tablefmt.money_text(r["pension"]),
                    tablefmt.money_text(r["tax"]), tablefmt.money_text(r["ni"]), r["periods"]))
    ctx.table(["Employee", "Gross", "Pension", "Tax", "NI", "Periods"], out, "lrrrrr")
    return EXIT_OK


def i_employee(args, ctx):
    staff = args.staff.strip().upper()
    if not staff_number_ok(staff):
        raise AdminError("%r is not a staff number" % args.staff)
    years = [label for label, _ in ctx.store.ytd_files()]
    if args.year:
        years = [args.year]
    hits = []
    for label in years:
        rows, _, _ = _load(ctx, label)
        for rec in rows:
            if rec["employee"] == staff:
                hits.append((label, rec))
    if not hits:
        ctx.say("%s not found in %s" % (staff, ", ".join(years) or "any file"))
        return EXIT_MISSING
    out = []
    for label, r in hits:
        net = r["gross"] - r["pension"] - r["tax"] - r["ni"]
        out.append((label, tablefmt.money_text(r["gross"]), tablefmt.money_text(r["pension"]),
                    tablefmt.money_text(r["tax"]), tablefmt.money_text(r["ni"]),
                    tablefmt.money_text(net), r["periods"]))
    ctx.table(["Year", "Gross", "Pension", "Tax", "NI", "Net", "Periods"], out, "lrrrrrr")
    ctx.say("%s staff" % ("agency" if is_agency_number(staff) else "direct"))
    return EXIT_OK


def i_check(args, ctx):
    rows, problems, path = _load(ctx, args.year)
    notes = list(problems)
    seen = {}
    for rec in rows:
        emp = rec["employee"]
        if not staff_number_ok(emp):
            notes.append("%s: not a staff number" % emp)
        if emp in seen:
            notes.append("%s: appears twice" % emp)
        seen[emp] = True
        if rec["periods"] > MAX_PERIODS:
            notes.append("%s: %d periods is more than a year holds" % (emp, rec["periods"]))
        if rec["periods"] == 0 and rec["gross"] > 0:
            notes.append("%s: pay with no periods" % emp)
        taken = rec["pension"] + rec["tax"] + rec["ni"]
        if taken > rec["gross"]:
            notes.append("%s: deductions %s exceed gross %s" % (
                emp, tablefmt.money_text(taken), tablefmt.money_text(rec["gross"])))
        if is_agency_number(emp) and rec["pension"] > 0:
            notes.append("%s: agency staff with pension taken (%s)" % (emp, PENSION_RATE_NOTE))
    ctx.say("%s: %s checked" % (os.path.basename(path), tablefmt.plural(len(rows), "row")))
    if not notes:
        ctx.say("no problems found")
        return EXIT_OK
    for note in notes:
        ctx.say("  " + note)
    ctx.say(tablefmt.plural(len(notes), "problem") + " found")
    return EXIT_MISSING


def i_totals(args, ctx):
    rows, _, _ = _load(ctx, args.year)
    groups = (("direct", [r for r in rows if not is_agency_number(r["employee"])]),
              ("agency", [r for r in rows if is_agency_number(r["employee"])]),
              ("all", rows))
    out = []
    for name, part in groups:
        t = totals_of(part)
        out.append((name, t["employees"], tablefmt.money_text(t["gross"]), tablefmt.money_text(t["pension"]),
                    tablefmt.money_text(t["tax"]), tablefmt.money_text(t["ni"]), tablefmt.money_text(t["net"])))
    ctx.table(["Group", "Staff", "Gross", "Pension", "Tax", "NI", "Net"], out, "lrrrrrr")
    return EXIT_OK


def i_compare(args, ctx):
    a_rows, _, _ = _load(ctx, args.year_a)
    b_rows, _, _ = _load(ctx, args.year_b)
    a = dict((r["employee"], r) for r in a_rows)
    b = dict((r["employee"], r) for r in b_rows)
    only_a = sorted(set(a) - set(b))
    only_b = sorted(set(b) - set(a))
    both = sorted(set(a) & set(b))
    ctx.say("%s: %d staff, %s: %d staff, %d in both" % (args.year_a, len(a), args.year_b, len(b), len(both)))
    if only_a:
        ctx.say("left after %s: %s" % (args.year_a, ", ".join(only_a[:12]) + (" ..." if len(only_a) > 12 else "")))
    if only_b:
        ctx.say("new in %s: %s" % (args.year_b, ", ".join(only_b[:12]) + (" ..." if len(only_b) > 12 else "")))
    swings = []
    for emp in both:
        old, new = a[emp]["gross"], b[emp]["gross"]
        if old == 0:
            continue
        pct = (new - old) * 100 // old
        if abs(pct) >= 30:
            swings.append((emp, tablefmt.money_text(old), tablefmt.money_text(new), "%d%%" % pct))
    if swings:
        ctx.say("")
        ctx.table(["Employee", args.year_a, args.year_b, "Change"], swings, "lrrr")
    return EXIT_OK


def i_bands(args, ctx):
    """How many people fall in each gross-pay band. Handy before the year-end tax run."""
    if args.width < 100 or args.width > 100000:
        raise AdminError("band width must be 100-100000 pounds")
    rows, _, _ = _load(ctx, args.year)
    if not rows:
        ctx.say("no rows")
        return EXIT_MISSING
    step = args.width * 100
    counts = {}
    for rec in rows:
        counts[rec["gross"] // step] = counts.get(rec["gross"] // step, 0) + 1
    top = max(counts.values())
    out = []
    for band in range(min(counts), max(counts) + 1):
        n = counts.get(band, 0)
        bar = "#" * max(1 if n else 0, (n * 30) // top)
        out.append(("%d-%d" % (band * args.width, (band + 1) * args.width - 1), n, bar))
    ctx.table(["Gross band", "Staff", ""], out, "lrl")
    return EXIT_OK
