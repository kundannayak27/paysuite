"""Work patterns and qualifying days.

SSP is paid for *qualifying days*: the days the employee has agreed with us to work (Mon-Fri by default).
Bank holidays that fall on a qualifying day are qualifying days.  A day does not stop being
qualifying because the employee would not have been paid for it.

Three ways a pattern can be built
  FIXED   one week mask repeated every week (the usual case)
  ROTA    a cycle of N week masks, anchored on a Monday
  SHIFTS  worked out from the timesheet: weekdays worked in at least half of the last 8 weeks

A mask is an int, bit 0 Monday .. bit 6 Sunday (dayutil.WEEKDAY_BITS).

History
  2014  FIXED only
  2015  ROTA for the warehouse four-on-four-off teams (ticket HR-2291)
  2016  SHIFTS for agency-to-direct transfers with no signed pattern
"""

from paysuite.core.dates import weekday, week_commencing
from paysuite.ssp.dayutil import WEEKDAY_BITS, DAY_NAMES, iter_days, parse_day

KIND_FIXED = "FIXED"
KIND_ROTA = "ROTA"
KIND_SHIFTS = "SHIFTS"

MON_FRI = 31
MON_SAT = 63
ALL_DAYS = 127
NO_DAYS = 0


class PatternError(ValueError):
    pass


class WorkPattern(object):
    def __init__(self, employee, kind, masks, anchor=None, note=""):
        if not masks:
            raise PatternError("pattern for %s has no weeks" % employee)
        for m in masks:
            if m < 0 or m > ALL_DAYS:
                raise PatternError("bad week mask %r for %s" % (m, employee))
        if kind == KIND_ROTA and anchor is None:
            raise PatternError("rota pattern for %s needs an anchor Monday" % employee)
        if kind == KIND_FIXED and len(masks) != 1:
            raise PatternError("fixed pattern for %s has %d weeks" % (employee, len(masks)))
        self.employee = employee
        self.kind = kind
        self.masks = list(masks)
        self.anchor = anchor
        self.note = note

    def week_mask(self, day):
        if len(self.masks) == 1:
            return self.masks[0]
        monday = week_commencing(day)
        idx = ((monday - self.anchor) // 7) % len(self.masks)
        return self.masks[idx]

    def works(self, day):
        return (self.week_mask(day) & WEEKDAY_BITS[weekday(day)]) != 0

    def per_week(self, day):
        """Qualifying days in the week containing `day`."""
        return bits_set(self.week_mask(day))

    def average_per_week(self):
        total = 0
        for m in self.masks:
            total += bits_set(m)
        return total / float(len(self.masks))

    def describe(self):
        if len(self.masks) == 1:
            return "%s %s" % (self.kind, mask_text(self.masks[0]))
        return "%s %s" % (self.kind, "/".join([mask_text(m) for m in self.masks]))

    def __repr__(self):
        return "<WorkPattern %s %s>" % (self.employee, self.describe())


def bits_set(mask):
    n = 0
    while mask:
        n += mask & 1
        mask >>= 1
    return n


def mask_text(mask):
    """'MTWTF--' style, seven characters."""
    out = ""
    for i in range(7):
        if mask & WEEKDAY_BITS[i]:
            out += "MTWTFSS"[i]
        else:
            out += "-"
    return out


def mask_from_text(text):
    """Accepts 'MTWTF--', '1111100', or 'Mon,Tue,Wed'.  PatternError otherwise."""
    text = text.strip()
    if len(text) == 7 and set(text) <= set("01"):
        m = 0
        for i in range(7):
            if text[i] == "1":
                m |= WEEKDAY_BITS[i]
        return m
    if len(text) == 7 and (text[0] in "M-") and text.replace("-", "") != "":
        letters = "MTWTFSS"
        m = 0
        for i in range(7):
            ch = text[i]
            if ch == "-":
                continue
            if ch != letters[i]:
                raise PatternError("bad pattern text %r" % text)
            m |= WEEKDAY_BITS[i]
        return m
    if text == "-------":
        return 0
    m = 0
    for part in text.replace(" ", "").split(","):
        if part[:3].title() not in DAY_NAMES:
            raise PatternError("bad day name %r in %r" % (part, text))
        m |= WEEKDAY_BITS[DAY_NAMES.index(part[:3].title())]
    return m


def default_pattern(employee):
    return WorkPattern(employee, KIND_FIXED, [MON_FRI], note="default")


def fixed(employee, mask_or_text):
    if isinstance(mask_or_text, str):
        mask_or_text = mask_from_text(mask_or_text)
    return WorkPattern(employee, KIND_FIXED, [mask_or_text])


def rota(employee, anchor, week_texts):
    masks = [mask_from_text(t) for t in week_texts]
    return WorkPattern(employee, KIND_ROTA, masks, anchor=anchor)


# --- qualifying day queries -----------------------------------------------------------------------

def is_qualifying(pattern, day):
    return pattern.works(day)


def qualifying_days(pattern, first, last):
    out = []
    for d in iter_days(first, last):
        if pattern.works(d):
            out.append(d)
    return out


def count_qualifying(pattern, first, last):
    n = 0
    for d in iter_days(first, last):
        if pattern.works(d):
            n += 1
    return n


def next_qualifying(pattern, day, limit=14):
    """First qualifying day on or after `day`, None if none in `limit` days."""
    for i in range(limit):
        if pattern.works(day + i):
            return day + i
    return None


def qualifying_weeks(pattern, first, last):
    """Yield (monday, [qualifying days in range]) for each pay week touching the range."""
    monday = week_commencing(first)
    while monday <= last:
        days = []
        for d in range(monday, monday + 7):
            if d < first or d > last:
                continue
            if pattern.works(d):
                days.append(d)
        yield monday, days
        monday += 7


# --- pattern book ---------------------------------------------------------------------------------

class PatternBook(object):
    """Pattern history per employee.  Changes take effect from a date."""

    def __init__(self):
        self._by_emp = {}

    def add(self, employee, from_day, pattern):
        rows = self._by_emp.setdefault(employee, [])
        rows.append((from_day, pattern))
        rows.sort(key=lambda r: r[0])

    def pattern_on(self, employee, day):
        rows = self._by_emp.get(employee)
        if not rows:
            return default_pattern(employee)
        chosen = None
        for from_day, pat in rows:
            if from_day <= day:
                chosen = pat
            else:
                break
        if chosen is None:
            # before the first recorded pattern: assume the first one applied (HR only keys the
            # change, never the start)
            chosen = rows[0][1]
        return chosen

    def changes(self, employee, first, last):
        """Pattern change dates falling strictly inside (first, last]."""
        out = []
        for from_day, pat in self._by_emp.get(employee, []):
            if first < from_day <= last:
                out.append(from_day)
        return out

    def employees(self):
        names = list(self._by_emp.keys())
        names.sort()
        return names

    def has_pattern(self, employee):
        return employee in self._by_emp

    def __len__(self):
        return len(self._by_emp)


class PatternSource(object):
    """What the calculators take: employee + day -> pattern.  Wraps a PatternBook, falling back to
    a shift-derived pattern when the book has nothing and shifts were supplied."""

    def __init__(self, book, shifts_by_emp=None):
        self.book = book
        self.shifts = shifts_by_emp or {}
        self._derived = {}

    def pattern_on(self, employee, day):
        if self.book.has_pattern(employee):
            return self.book.pattern_on(employee, day)
        if employee in self.shifts:
            key = (employee, week_commencing(day))
            if key not in self._derived:
                self._derived[key] = pattern_from_shifts(employee, self.shifts[employee], day)
            return self._derived[key]
        return default_pattern(employee)


# --- SHIFTS patterns ------------------------------------------------------------------------------

def pattern_from_shifts(employee, shifts, before_day, weeks=8):
    """Weekdays worked in at least half of the `weeks` pay weeks before `before_day`.

    `shifts` are paysuite Shift objects (only in_text is read).  Night shifts count on the day they
    start.  If fewer than 2 weeks of history exist, fall back to Mon-Fri.
    """
    monday = week_commencing(before_day)
    first = monday - 7 * weeks
    seen = {}
    weeks_seen = set()
    for sh in shifts:
        d = parse_day(sh.in_text[:10])
        if d is None or d < first or d >= monday:
            continue
        if sh.employee != employee:
            continue
        wk = week_commencing(d)
        weeks_seen.add(wk)
        key = (wk, weekday(d))
        seen[key] = 1
    if len(weeks_seen) < 2:
        return WorkPattern(employee, KIND_SHIFTS, [MON_FRI], note="short history")
    counts = [0] * 7
    for (wk, wd) in seen:
        counts[wd] += 1
    need = (len(weeks_seen) + 1) // 2
    mask = 0
    for wd in range(7):
        if counts[wd] >= need:
            mask |= WEEKDAY_BITS[wd]
    if mask == 0:
        mask = MON_FRI
    return WorkPattern(employee, KIND_SHIFTS, [mask], note="from %d weeks" % len(weeks_seen))


def weeks_on_pattern(pattern, first, last):
    """Pay weeks (possibly part) in range with their qualifying day count, as a list of tuples."""
    out = []
    for monday, days in qualifying_weeks(pattern, first, last):
        out.append((monday, len(days)))
    return out


def merge_masks(masks):
    m = 0
    for x in masks:
        m |= x
    return m


def pattern_summary_line(pattern):
    # used by the case file header
    return "%-6s %-9s %s  avg %.1f d/w" % (pattern.employee, pattern.kind, pattern.describe(),
                                           pattern.average_per_week())


def parse_pattern_line(line):
    """Pattern feed line:  employee,from_day,kind,anchor,weeks

    FIXED   E1001,2015-04-06,FIXED,,MTWTF--
    ROTA    E1002,2015-04-06,ROTA,2015-04-06,MTWT---|----FSS
    Returns (employee, from_day, pattern); raises PatternError.
    """
    parts = [p.strip() for p in line.rstrip("\n").split(",")]
    if len(parts) != 5:
        raise PatternError("expected 5 fields, got %d" % len(parts))
    emp, from_text, kind, anchor_text, weeks_text = parts
    from_day = parse_day(from_text)
    if from_day is None:
        raise PatternError("bad from date %r" % from_text)
    kind = kind.upper()
    if kind == KIND_FIXED:
        return emp, from_day, fixed(emp, weeks_text)
    if kind == KIND_ROTA:
        anchor = parse_day(anchor_text)
        if anchor is None:
            raise PatternError("bad anchor %r" % anchor_text)
        return emp, from_day, rota(emp, week_commencing(anchor), weeks_text.split("|"))
    raise PatternError("unknown kind %r" % kind)
