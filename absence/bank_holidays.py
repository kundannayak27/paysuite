"""Bank holidays and what they mean for part-timers.

Two sources of dates:

* ``_FIXED`` -- the published lists for England & Wales and for Scotland, typed in by hand from the
  gov.uk pages (2019-2027). These win.
* ``rule_holidays(year, region)`` -- worked out from the rules (Easter, first/last Monday...). Used
  for years outside the table and by ``check_table`` to catch typing mistakes.

Part-timers: a full-timer is given the bank holiday as a day off whatever it falls on. A part-timer
who does not normally work that weekday gets nothing for it, so their *entitlement* is topped up by the
pro-rata share instead (``pro_rata_hours``); a part-timer who does work the weekday simply has the day
off at contracted hours (``off_on_holiday``) and the pro-rata share is not added again. See the 2021
note in ``holiday_plan``.

Working a bank holiday is paid at double time (Christmas Day triple); ``worked_multiplier_pct`` is only
used by the what-if screen -- the pay engine has its own copy in calc.holiday.
"""

from datetime import date, timedelta

from paysuite.absence.states import BadDateRange
from paysuite.absence.store import FULL_TIME_WEEK
from paysuite.core.dates import day_text, weekday
from paysuite.tables import sites as _sites

ENG = "ENG"
SCO = "SCO"

# Sites whose staff follow the Scottish list. Everything else follows England & Wales.
_SCOTTISH_SITES = frozenset(["GLA1"])

# A full-time employee's bank holiday allowance is eight working days of 8.00 hours.
FULL_TIME_BH_DAYS = 8
FULL_TIME_BH_HOURS = FULL_TIME_BH_DAYS * 800

_FIXED = {
    2019: {
        ENG: ["2019-01-01", "2019-04-19", "2019-04-22", "2019-05-06", "2019-05-27", "2019-08-26",
              "2019-12-25", "2019-12-26"],
        SCO: ["2019-01-01", "2019-01-02", "2019-04-19", "2019-05-06", "2019-05-27", "2019-08-05",
              "2019-12-25", "2019-12-26"],
    },
    2020: {
        ENG: ["2020-01-01", "2020-04-10", "2020-04-13", "2020-05-08", "2020-05-25", "2020-08-31",
              "2020-12-25", "2020-12-28"],
        SCO: ["2020-01-01", "2020-01-02", "2020-04-10", "2020-05-08", "2020-05-25", "2020-08-03",
              "2020-12-25", "2020-12-28"],
    },
    2021: {
        ENG: ["2021-01-01", "2021-04-02", "2021-04-05", "2021-05-03", "2021-05-31", "2021-08-30",
              "2021-12-27", "2021-12-28"],
        SCO: ["2021-01-01", "2021-01-04", "2021-04-02", "2021-05-03", "2021-05-31", "2021-08-02",
              "2021-12-27", "2021-12-28"],
    },
    2022: {
        # 2022: spring bank holiday moved to 2 June and an extra day on 3 June for the Jubilee
        ENG: ["2022-01-03", "2022-04-15", "2022-04-18", "2022-05-02", "2022-06-02", "2022-06-03",
              "2022-08-29", "2022-12-26", "2022-12-27"],
        SCO: ["2022-01-03", "2022-01-04", "2022-04-15", "2022-05-02", "2022-06-02", "2022-06-03",
              "2022-08-01", "2022-12-26", "2022-12-27"],
    },
    2023: {
        # extra day for the Coronation on 8 May
        ENG: ["2023-01-02", "2023-04-07", "2023-04-10", "2023-05-01", "2023-05-08", "2023-05-29",
              "2023-08-28", "2023-12-25", "2023-12-26"],
        SCO: ["2023-01-02", "2023-01-03", "2023-04-07", "2023-05-01", "2023-05-08", "2023-05-29",
              "2023-08-07", "2023-12-25", "2023-12-26"],
    },
    2024: {
        ENG: ["2024-01-01", "2024-03-29", "2024-04-01", "2024-05-06", "2024-05-27", "2024-08-26",
              "2024-12-25", "2024-12-26"],
        SCO: ["2024-01-01", "2024-01-02", "2024-03-29", "2024-05-06", "2024-05-27", "2024-08-05",
              "2024-12-25", "2024-12-26"],
    },
    2025: {
        ENG: ["2025-01-01", "2025-04-18", "2025-04-21", "2025-05-05", "2025-05-26", "2025-08-25",
              "2025-12-25", "2025-12-26"],
        SCO: ["2025-01-01", "2025-01-02", "2025-04-18", "2025-05-05", "2025-05-26", "2025-08-04",
              "2025-12-25", "2025-12-26"],
    },
    2026: {
        ENG: ["2026-01-01", "2026-04-03", "2026-04-06", "2026-05-04", "2026-05-25", "2026-08-31",
              "2026-12-25", "2026-12-28"],
        SCO: ["2026-01-01", "2026-01-02", "2026-04-03", "2026-05-04", "2026-05-25", "2026-08-03",
              "2026-12-25", "2026-12-28"],
    },
    2027: {
        ENG: ["2027-01-01", "2027-03-26", "2027-03-29", "2027-05-03", "2027-05-31", "2027-08-30",
              "2027-12-27", "2027-12-28"],
        SCO: ["2027-01-01", "2027-01-04", "2027-03-26", "2027-05-03", "2027-05-31", "2027-08-02",
              "2027-12-27", "2027-12-28"],
    },
}


def _ordinal_of(text):
    y, m, d = [int(x) for x in text.split("-")]
    return date(y, m, d).toordinal()


def easter_sunday(year):
    """Gregorian Easter (anonymous algorithm). Returns a date."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _first_monday(year, month):
    d = date(year, month, 1)
    while d.weekday() != 0:
        d += timedelta(days=1)
    return d


def _last_monday(year, month):
    d = date(year + (month == 12), (month % 12) + 1, 1) - timedelta(days=1)
    while d.weekday() != 0:
        d -= timedelta(days=1)
    return d


def _next_weekday(d):
    while d.weekday() > 4:
        d += timedelta(days=1)
    return d


def rule_holidays(year, region=ENG):
    """Bank holidays worked out from the rules, as a sorted list of day ordinals.

    Does *not* know about one-off extra days (Jubilee, Coronation) -- those only exist in ``_FIXED``.
    Scottish second-of-January and August summer holiday are included for SCO.
    """
    out = []
    ny = date(year, 1, 1)
    out.append(_next_weekday(ny))
    if region == SCO:
        second = date(year, 1, 2)
        if ny.weekday() >= 5 or _next_weekday(ny) == second:
            second = _next_weekday(_next_weekday(ny) + timedelta(days=1))
        elif second.weekday() > 4:
            second = _next_weekday(second)
        out.append(second)
    easter = easter_sunday(year)
    out.append(easter - timedelta(days=2))
    if region == ENG:
        out.append(easter + timedelta(days=1))
    out.append(_first_monday(year, 5))
    out.append(_last_monday(year, 5))
    if region == ENG:
        out.append(_last_monday(year, 8))
    else:
        out.append(_first_monday(year, 8))
    xmas = date(year, 12, 25)
    box = date(year, 12, 26)
    if xmas.weekday() == 5:
        out.extend([xmas + timedelta(days=2), box + timedelta(days=2)])
    elif xmas.weekday() == 6:
        out.extend([xmas + timedelta(days=2), box + timedelta(days=1)])
    elif box.weekday() == 5:
        out.extend([xmas, box + timedelta(days=2)])
    else:
        out.extend([xmas, box])
    return sorted(set(d.toordinal() for d in out))


def region_for_site(site):
    """ENG or SCO for a site code. Unknown sites are treated as England (see tables.sites note)."""
    if str(site).upper() in _SCOTTISH_SITES:
        return SCO
    return ENG


def region_name(region):
    return {ENG: "England and Wales", SCO: "Scotland"}.get(region, region)


_cache = {}


def holidays_for(year, region=ENG):
    """Sorted list of day ordinals."""
    key = (year, region)
    if key not in _cache:
        fixed = _FIXED.get(year, {}).get(region)
        if fixed is not None:
            _cache[key] = sorted(_ordinal_of(t) for t in fixed)
        else:
            _cache[key] = rule_holidays(year, region)
    return list(_cache[key])


def holidays_between(first, last, region=ENG):
    if last < first:
        raise BadDateRange("range ends before it starts", first=first, last=last)
    y0 = date.fromordinal(first).year
    y1 = date.fromordinal(last).year
    out = []
    for y in range(y0, y1 + 1):
        for d in holidays_for(y, region):
            if first <= d <= last:
                out.append(d)
    return out


def is_bank_holiday(day, region=ENG):
    year = date.fromordinal(day).year
    return day in holidays_for(year, region)


def is_bank_holiday_at_site(day, site):
    return is_bank_holiday(day, region_for_site(site))


def check_table(year, region=ENG):
    """Differences between the typed list and the rule-derived one, as (only_typed, only_rules).

    Years with one-off extra days will always show a difference; that is expected.
    """
    typed = set(holidays_for(year, region))
    ruled = set(rule_holidays(year, region))
    return (sorted(typed - ruled), sorted(ruled - typed))


def worked_multiplier_pct(day):
    """Pay multiplier in per cent for working on ``day`` if it is a bank holiday, else 100."""
    d = date.fromordinal(day)
    if d.month == 12 and d.day == 25:
        return 300
    if is_bank_holiday(day, ENG) or is_bank_holiday(day, SCO):
        return 200
    return 100


# ---------------------------------------------------------------------------------------------
# part-timers
# ---------------------------------------------------------------------------------------------

def pro_rata_hours(pattern, year, region=ENG):
    """Bank holiday allowance for a pattern in hundredths of an hour, for the whole year.

    The count of that year's holidays (not always eight: 2022 and 2023 had nine) is scaled by the
    contracted week over the full-time week and rounded half up to a quarter hour.
    """
    count = len(holidays_for(year, region))
    full = count * 800
    raw = full * pattern.weekly_hours()
    scaled, rem = divmod(raw, FULL_TIME_WEEK)
    if rem * 2 >= FULL_TIME_WEEK:
        scaled += 1
    # round to nearest 25 (quarter hour), half up
    q, r = divmod(scaled, 25)
    if r >= 13:
        q += 1
    return q * 25


def off_on_holiday(pattern, year, region=ENG):
    """Bank holidays falling on days the pattern works: list of (day, hours100)."""
    out = []
    for d in holidays_for(year, region):
        h = pattern.hours_on(d)
        if h:
            out.append((d, h))
    return out


def holiday_plan(pattern, year, region=ENG):
    """What a part-timer gets for bank holidays in a year.

    Returns a dict:
        'allowance'  pro-rata hours (hundredths) the year is worth
        'taken'      hours (hundredths) that fall on working days and so are off automatically
        'topup'      hours still to be added to their leave entitlement (never negative)
        'days'       the days off automatically (ordinals)

    2021 note: before 2021 the top-up was the full allowance whatever the pattern, which paid a
    Mon-Wed worker twice for Easter Monday. The ``taken`` deduction was added then.
    """
    allowance = pro_rata_hours(pattern, year, region)
    auto = off_on_holiday(pattern, year, region)
    taken = sum(h for _, h in auto)
    topup = allowance - taken
    if topup < 0:
        topup = 0
    return {
        "allowance": allowance,
        "taken": taken,
        "topup": topup,
        "days": [d for d, _ in auto],
    }


def lost_holidays(pattern, year, region=ENG):
    """Holidays on non-working weekdays: the ones the top-up is compensating for."""
    out = []
    for d in holidays_for(year, region):
        if weekday(d) < 5 and not pattern.works_on(d):
            out.append(d)
    return out


def working_days_excluding_holidays(pattern, first, last, region=ENG):
    """Working days in the range that are not bank holidays: the count leave is charged against."""
    n = 0
    d = first
    while d <= last:
        if pattern.works_on(d) and not is_bank_holiday(d, region):
            n += 1
        d += 1
    return n


def hours_excluding_holidays(pattern, first, last, region=ENG):
    total = 0
    d = first
    while d <= last:
        if not is_bank_holiday(d, region):
            total += pattern.hours_on(d)
        d += 1
    return total


def holiday_listing(year, region=ENG):
    """Text lines for the help page."""
    lines = ["Bank holidays %d (%s)" % (year, region_name(region))]
    for d in holidays_for(year, region):
        lines.append("  %s  %s" % (day_text(d), "MTWTFSS"[weekday(d)]))
    return lines


def site_listing(year):
    """For each known site, which list it follows. The registry lives in tables.sites."""
    rows = []
    for code in sorted(_sites.SITE_NAMES):
        rows.append((code, _sites.SITE_NAMES[code], region_for_site(code), len(holidays_for(year, region_for_site(code)))))
    return rows
