"""calendar group: pay weeks and pay periods on the calendar.

Pay weeks run Monday to Sunday and a pay period is two of them.  The grid of periods is anchored on a
Monday (--anchor, default the first Monday of 2023, which is where the 2023 schedule started); the
records in payruns.json always win over the grid when they disagree, because a run that was moved
is what will actually happen.

    calendar year YEAR [--anchor D]      periods whose pay date falls in YEAR
    calendar find DATE                   which pay week / period a date is in
    calendar weeks --from D [--count N]
    calendar next                        next pay date from today
    calendar gaps YEAR                   grid periods in YEAR with no pay run record
"""

from paysuite.admin import tablefmt
from paysuite.admin.cmd_payruns import cutoff_of, make_id, payday_of, period_end
from paysuite.admin.context import AdminError, EXIT_MISSING, EXIT_OK, describe_day, need_day
from paysuite.core import dates

DEFAULT_ANCHOR = "2023-01-02"


def register(sub):
    grp = sub.add_parser("calendar", aliases=["cal"], help="pay weeks and periods")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True

    p = gsub.add_parser("year")
    p.add_argument("year", type=int)
    p.add_argument("--anchor", default=DEFAULT_ANCHOR)
    p.set_defaults(func=cal_year, action="calendar.year", reads=True)

    p = gsub.add_parser("find")
    p.add_argument("date")
    p.add_argument("--anchor", default=DEFAULT_ANCHOR)
    p.set_defaults(func=cal_find, action="calendar.find", reads=True)

    p = gsub.add_parser("weeks")
    p.add_argument("--from", dest="first", required=True)
    p.add_argument("--count", type=int, default=8)
    p.set_defaults(func=cal_weeks, action="calendar.weeks", reads=True)

    p = gsub.add_parser("next")
    p.add_argument("--anchor", default=DEFAULT_ANCHOR)
    p.set_defaults(func=cal_next, action="calendar.next", reads=True)

    p = gsub.add_parser("gaps")
    p.add_argument("year", type=int)
    p.add_argument("--anchor", default=DEFAULT_ANCHOR)
    p.set_defaults(func=cal_gaps, action="calendar.gaps", reads=True)


def _anchor(text):
    day = need_day(text, "anchor")
    if dates.weekday(day) != 0:
        raise AdminError("anchor %s is not a Monday" % text)
    return day


def grid_start(anchor, day):
    """Start of the grid period containing ``day`` (works before the anchor too)."""
    return anchor + ((day - anchor) // 14) * 14


def grid_between(anchor, first_day, last_day):
    """Starts of every grid period that overlaps [first_day, last_day]."""
    start = grid_start(anchor, first_day)
    out = []
    while start <= last_day:
        out.append(start)
        start += 14
    return out


def _year_bounds(year):
    first = dates.day_of(dates.parse_stamp("%04d-01-01 00:00" % year))
    last = dates.day_of(dates.parse_stamp("%04d-12-31 00:00" % year))
    return first, last


def _record_for(runs, day):
    for rec in runs:
        if rec["status"] == "cancelled":
            continue
        if rec["start"] <= day < rec["start"] + 14:
            return rec
    return None


def cal_year(args, ctx):
    if args.year < 2000 or args.year > 2099:
        raise AdminError("year must be 2000-2099")
    anchor = _anchor(args.anchor)
    first, last = _year_bounds(args.year)
    runs = ctx.store.load("payruns")
    rows = []
    for start in grid_between(anchor, first - 14, last):
        pay = payday_of(start)
        if pay < first or pay > last:
            continue
        rec = _record_for(runs, start)
        rows.append((make_id(start), dates.day_text(start), dates.day_text(period_end(start)),
                     dates.day_text(cutoff_of(start)), dates.day_text(pay),
                     rec["status"] if rec else "-"))
    ctx.table(["Id", "From", "To", "Cut-off", "Pay date", "Record"], rows)
    ctx.say("%s paid in %d" % (tablefmt.plural(len(rows), "period"), args.year))
    return EXIT_OK


def cal_find(args, ctx):
    day = need_day(args.date)
    anchor = _anchor(args.anchor)
    week = dates.week_commencing(day)
    runs = ctx.store.load("payruns")
    rec = _record_for(runs, day)
    if rec is not None:
        start = rec["start"]
        source = "pay run %s (%s)" % (rec["id"], rec["status"])
    else:
        start = grid_start(anchor, day)
        source = "grid anchored on %s, no pay run recorded" % dates.day_text(anchor)
    pairs = [
        ("Date", describe_day(day)),
        ("Pay week", "%s to %s" % (describe_day(week), describe_day(week + 6))),
        ("Pay period", "%s to %s" % (dates.day_text(start), dates.day_text(period_end(start)))),
        ("Week of period", "1" if day < start + 7 else "2"),
        ("Pay date", describe_day(payday_of(start))),
        ("Source", source),
    ]
    ctx.say_lines(tablefmt.key_value_block(pairs))
    return EXIT_OK


def cal_weeks(args, ctx):
    day = need_day(args.first)
    if args.count < 1 or args.count > 104:
        raise AdminError("count must be 1-104")
    week = dates.week_commencing(day)
    rows = []
    for n in range(args.count):
        start = week + 7 * n
        rows.append((dates.day_text(start), dates.day_text(start + 6)))
    ctx.table(["Monday", "Sunday"], rows)
    return EXIT_OK


def cal_next(args, ctx):
    anchor = _anchor(args.anchor)
    today = ctx.today_day()
    runs = ctx.store.load("payruns")
    best = None
    for rec in runs:
        if rec["status"] in ("cancelled", "paid"):
            continue
        pay = payday_of(rec["start"])
        if pay >= today and (best is None or pay < best[0]):
            best = (pay, "pay run %s" % rec["id"])
    if best is None:
        start = grid_start(anchor, today - 5)
        while payday_of(start) < today:
            start += 14
        best = (payday_of(start), "grid, no run recorded")
    ctx.say("next pay date %s (%s)" % (describe_day(best[0]), best[1]))
    return EXIT_OK


def cal_gaps(args, ctx):
    anchor = _anchor(args.anchor)
    first, last = _year_bounds(args.year)
    runs = ctx.store.load("payruns")
    missing = []
    for start in grid_between(anchor, first - 14, last):
        if not first <= payday_of(start) <= last:
            continue
        if _record_for(runs, start) is None:
            missing.append(start)
    if not missing:
        ctx.say("every period paid in %d has a record" % args.year)
        return EXIT_OK
    ctx.table(["Id", "From", "Pay date"], [(make_id(s), dates.day_text(s), dates.day_text(payday_of(s)))
                                           for s in missing])
    return EXIT_MISSING
