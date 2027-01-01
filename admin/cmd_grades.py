"""grades group: the grade register (rates are pence per hour).

Changing a rate here changes the register only.  The pay engine reads Annex A from the suite, so a
rate change has to be made in both places; 'grades compare' lists where they differ and is what the
period-close checklist uses.

    grades list
    grades show GRADE
    grades history GRADE
    grades setrate GRADE POUNDS [--effective YYYY-MM-DD] [--yes]
    grades setnight GRADE PERCENT|none
    grades compare
    grades uplift PERCENT           preview only, changes nothing
    grades hourcost GRADE [--site S] [--night] [--overtime] [--agency]
"""

from paysuite.admin import tablefmt
from paysuite.admin.context import (AdminError, EXIT_MISSING, EXIT_OK, EXIT_REFUSED, is_yes, need_day)
from paysuite.core import dates
from paysuite.tables import grades as suite_grades

# a rate more than this far from the old one needs the --yes flag even in scripts
BIG_MOVE_PERCENT = 8


def register(sub):
    grp = sub.add_parser("grades", help="grade register")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True

    p = gsub.add_parser("list")
    p.set_defaults(func=g_list, action="grades.list", reads=True)

    p = gsub.add_parser("show")
    p.add_argument("grade")
    p.set_defaults(func=g_show, action="grades.show", reads=True)

    p = gsub.add_parser("history")
    p.add_argument("grade")
    p.set_defaults(func=g_history, action="grades.history", reads=True)

    p = gsub.add_parser("setrate")
    p.add_argument("grade")
    p.add_argument("pounds")
    p.add_argument("--effective", help="date the rate starts (default today)")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=g_setrate, action="grades.setrate")

    p = gsub.add_parser("setnight")
    p.add_argument("grade")
    p.add_argument("percent")
    p.set_defaults(func=g_setnight, action="grades.setnight")

    p = gsub.add_parser("compare", help="register against the suite's Annex A")
    p.set_defaults(func=g_compare, action="grades.list", reads=True)

    p = gsub.add_parser("uplift", help="preview a general pay rise")
    p.add_argument("percent")
    p.set_defaults(func=g_uplift, action="grades.list", reads=True)

    p = gsub.add_parser("hourcost", help="what one paid hour costs the company")
    p.add_argument("grade")
    p.add_argument("--site", default="")
    p.add_argument("--night", action="store_true")
    p.add_argument("--overtime", action="store_true")
    p.add_argument("--agency", action="store_true")
    p.set_defaults(func=g_hourcost, action="grades.show", reads=True)


def _grade(ctx, code):
    code = code.strip().upper()
    reg = ctx.store.load("grades")
    if code not in reg:
        raise AdminError("no such grade: %s" % code, EXIT_MISSING)
    return code, reg[code]


def round_half_up_div(num, den):
    """Integer num/den rounded half up (positive numbers only)."""
    return (num * 2 + den) // (den * 2)


def uplift_rate(rate, percent_hundredths):
    """Rate in pence after a rise given in hundredths of a percent (3.5% = 350)."""
    return round_half_up_div(rate * (10000 + percent_hundredths), 10000)


def parse_percent(text):
    """'3.5' -> 350 (hundredths of a percent). Returns None when it is not a number with at most
    two decimals."""
    text = text.strip()
    if text.startswith("-"):
        return None
    pence = tablefmt.parse_money(text)  # same shape: digits, optional 2 decimals
    return pence


def g_list(args, ctx):
    reg = ctx.store.load("grades")
    rows = []
    for code in sorted(reg):
        rec = reg[code]
        night = rec.get("night_pct")
        rows.append((code, rec.get("name", ""), tablefmt.money_text(rec["rate"]),
                     "std" if night is None else "%d%%" % night,
                     "exempt" if rec.get("ot_exempt") else ""))
    ctx.table(["Grade", "Description", "Rate/h", "Night", "Overtime"], rows, "llrrl")
    return EXIT_OK


def g_show(args, ctx):
    code, rec = _grade(ctx, args.grade)
    pairs = [
        ("Grade", code),
        ("Description", rec.get("name", "")),
        ("Rate", tablefmt.rate_text(rec["rate"])),
        ("Night supplement", "standard" if rec.get("night_pct") is None else "%d%%" % rec["night_pct"]),
        ("Overtime exempt", tablefmt.yes_no(rec.get("ot_exempt"))),
    ]
    hist = rec.get("history", [])
    pairs.append(("Rate changes", str(len(hist))))
    ctx.say_lines(tablefmt.key_value_block(pairs))
    if suite_grades.known_grade(code) and suite_grades.hourly_rate(code) != rec["rate"]:
        ctx.say("")
        ctx.say("  the suite's Annex A still says %s" % tablefmt.rate_text(suite_grades.hourly_rate(code)))
    return EXIT_OK


def g_history(args, ctx):
    code, rec = _grade(ctx, args.grade)
    rows = []
    # the suite keeps issue-by-issue rates; show them first, then the changes made here
    for issue in sorted(suite_grades.RATE_HISTORY):
        old = suite_grades.RATE_HISTORY[issue].get(code)
        if old is not None:
            rows.append(("issue %d" % issue, tablefmt.money_text(old), "", "standard"))
    for item in rec.get("history", []):
        rows.append((item["effective"], tablefmt.money_text(item["rate"]), item.get("by", ""), "register"))
    ctx.table(["From", "Rate/h", "By", "Source"], rows, "lrll")
    return EXIT_OK


def g_setrate(args, ctx):
    code, rec = _grade(ctx, args.grade)
    pence = tablefmt.parse_money(args.pounds)
    if pence is None or pence <= 0:
        raise AdminError("rate %r is not an amount in pounds" % args.pounds)
    if pence < 600 or pence > 5000:
        raise AdminError("rate %s is outside 6.00-50.00 an hour; refusing" % tablefmt.money_text(pence))
    if args.effective:
        eff_day = need_day(args.effective, "effective date")
    else:
        eff_day = ctx.today_day()
    old = rec["rate"]
    if pence == old:
        ctx.say("%s is already %s" % (code, tablefmt.rate_text(old)))
        return EXIT_MISSING
    move = abs(pence - old) * 100 // old
    if move >= BIG_MOVE_PERCENT:
        ctx.warn("that is a %d%% change" % move)
    if ctx.needs_confirmation() and not args.yes:
        answer = input("Set %s from %s to %s effective %s? [y/N] " % (
            code, tablefmt.rate_text(old), tablefmt.rate_text(pence), dates.day_text(eff_day)))
        if not is_yes(answer):
            ctx.say("rate unchanged")
            return EXIT_REFUSED
    elif move >= BIG_MOVE_PERCENT and not args.yes:
        raise AdminError("large change with confirmation off: pass --yes", EXIT_REFUSED)
    rec.setdefault("history", []).append({"effective": dates.day_text(eff_day), "rate": pence,
                                          "by": ctx.user, "was": old})
    rec["rate"] = pence
    ctx.store.touch("grades")
    ctx.store.flush()
    ctx.say("%s now %s" % (code, tablefmt.rate_text(pence)))
    if suite_grades.known_grade(code):
        ctx.say("remember to change Annex A in the suite as well ('grades compare' will remind you)")
    return EXIT_OK


def g_setnight(args, ctx):
    code, rec = _grade(ctx, args.grade)
    word = args.percent.strip().lower()
    if word in ("none", "std", "standard"):
        rec["night_pct"] = None
    else:
        if not word.isdigit():
            raise AdminError("percent must be a whole number or 'none'")
        value = int(word)
        if value > 100:
            raise AdminError("night supplement over 100%% is not plausible (%d)" % value)
        rec["night_pct"] = value
    ctx.store.touch("grades")
    ctx.store.flush()
    ctx.say("%s night supplement: %s" % (code, "standard" if rec["night_pct"] is None
                                         else "%d%%" % rec["night_pct"]))
    return EXIT_OK


def g_compare(args, ctx):
    reg = ctx.store.load("grades")
    rows = []
    for code in sorted(set(reg) | set(suite_grades.GRADE_RATES)):
        mine = reg.get(code)
        theirs = suite_grades.GRADE_RATES.get(code)
        if mine is None:
            rows.append((code, "-", tablefmt.money_text(theirs), "missing from register"))
        elif theirs is None:
            rows.append((code, tablefmt.money_text(mine["rate"]), "-", "not in Annex A"))
        elif mine["rate"] != theirs:
            diff = mine["rate"] - theirs
            rows.append((code, tablefmt.money_text(mine["rate"]), tablefmt.money_text(theirs),
                         "register %s%s" % ("+" if diff > 0 else "", tablefmt.money_text(diff))))
        else:
            mine_night = mine.get("night_pct")
            if mine_night != suite_grades.NIGHT_GRADE_PERCENT.get(code):
                rows.append((code, tablefmt.money_text(mine["rate"]), tablefmt.money_text(theirs),
                             "night percent differs"))
    if not rows:
        ctx.say("register and Annex A agree")
        return EXIT_OK
    ctx.table(["Grade", "Register", "Annex A", "Difference"], rows, "lrrl")
    return EXIT_MISSING


def g_uplift(args, ctx):
    hundredths = parse_percent(args.percent)
    if hundredths is None:
        raise AdminError("percent %r is not a number" % args.percent)
    if hundredths > 2500:
        raise AdminError("uplift over 25% -- not previewing that")
    reg = ctx.store.load("grades")
    rows = []
    for code in sorted(reg):
        rate = reg[code]["rate"]
        new = uplift_rate(rate, hundredths)
        rows.append((code, tablefmt.money_text(rate), tablefmt.money_text(new),
                     tablefmt.money_text(new - rate)))
    ctx.table(["Grade", "Now", "After", "Rise"], rows, "lrrr")
    ctx.say("preview only: nothing has been changed")
    return EXIT_OK


def g_hourcost(args, ctx):
    """Rough cost of a paid hour for budgeting. Uses the register rate, the site allowance from the
    register, the night percentage, time and a half (agency is plain time) and then 12% on-cost for
    direct staff or the 18% agency fee.  Every step rounds to the penny, half up."""
    code, rec = _grade(ctx, args.grade)
    rate = rec["rate"]
    steps = [("basic", rate)]
    if args.site:
        site = ctx.store.load("sites").get(args.site.strip().upper())
        if site is None:
            raise AdminError("no such site: %s" % args.site, EXIT_MISSING)
        if site.get("allowance"):
            steps.append(("site allowance", site["allowance"]))
    base = sum(v for _, v in steps)
    if args.night:
        pct = rec.get("night_pct")
        pct = 20 if pct is None else pct
        steps.append(("night %d%%" % pct, round_half_up_div(rate * pct, 100)))
    if args.overtime and not args.agency:
        if rec.get("ot_exempt"):
            ctx.warn("%s is overtime exempt; showing the hour anyway" % code)
        steps.append(("overtime half", round_half_up_div(base, 2)))
    wage = sum(v for _, v in steps)
    if args.agency:
        extra = round_half_up_div(wage * 18, 100)
        steps.append(("agency fee 18%", extra))
    else:
        extra = round_half_up_div(wage * 12, 100)
        steps.append(("on-cost 12%", extra))
    rows = [(label, tablefmt.money_text(v)) for label, v in steps]
    rows.append(("total", tablefmt.money_text(wage + extra)))
    ctx.table(["Element", "Pounds"], rows, "lr")
    return EXIT_OK


# ---- old 2018 helper, still used by the budget workbook macro ----------------------------------

def rate_in_pounds(code):
    """Basic rate for ``code`` as a float in pounds. Floats are fine here, it only feeds a budget sheet."""
    return suite_grades.hourly_rate(code) / 100.0
