"""Adapter for Paxton Net2 T&A clocking terminals.

Turns the terminal's punch records into timesheet lines in the PS-27 export format (clause 4.1). Each
employee's punches are paired in time order: an in-punch followed by the next out-punch is a shift.
Punch pairs closer than MERGE_MINUTES are joined, as the terminals' own software used to do before the
merge rule moved into paysuite (clause 4.4).

Not used by paysuite itself: sites with these terminals run ``convert`` on the exports and feed the
result to paysuite.
"""

from datetime import datetime

PRODUCT = "Paxton Net2 T&A"
STAMP_FORMAT = "%d/%m/%Y %H:%M"
IN_EVENT = "IN"
OUT_EVENT = "OUT"
MERGE_MINUTES = 5
DEFAULT_GRADE = "A1"
DEFAULT_BREAK = 0

# key=value&key=value records: badge, type, time, location


class Punch(object):
    __slots__ = ("badge", "event", "when", "site", "raw")

    def __init__(self, badge, event, when, site, raw):
        self.badge = badge
        self.event = event
        self.when = when
        self.site = site
        self.raw = raw


class AdapterReport(object):
    def __init__(self):
        self.records = 0
        self.shifts = 0
        self.unpaired = []
        self.unreadable = []

    def lines(self):
        out = ["%s: %d record(s), %d shift(s)" % (PRODUCT, self.records, self.shifts)]
        for raw in self.unreadable:
            out.append("  unreadable: %s" % raw)
        for punch in self.unpaired:
            out.append("  unpaired %s punch for %s at %s" % (punch.event, punch.badge, punch.when))
        return out


def parse_stamp(text):
    try:
        return datetime.strptime(text.strip(), STAMP_FORMAT)
    except ValueError:
        return None


def parse_record(raw):
    fields = {}
    for part in raw.split("&"):
        if "=" in part:
            key, value = part.split("=", 1)
            fields[key.strip().lower()] = value.strip()
    when = parse_stamp(fields.get("time", ""))
    if when is None or "badge" not in fields:
        return None
    return Punch(fields["badge"], fields.get("type", ""), when, fields.get("location", "").upper(), raw)


def read_punches(lines, report):
    punches = []
    for raw in lines:
        raw = raw.rstrip("\r\n")
        if not raw.strip() or raw.startswith("#"):
            continue
        report.records += 1
        punch = parse_record(raw)
        if punch is None:
            report.unreadable.append(raw)
            continue
        punches.append(punch)
    return punches


def pair_punches(punches, report):
    """[(badge, site, start, end), ...] from punches, per employee in time order."""
    by_badge = {}
    for punch in punches:
        by_badge.setdefault(punch.badge, []).append(punch)
    shifts = []
    for badge in sorted(by_badge):
        open_punch = None
        for punch in sorted(by_badge[badge], key=lambda p: p.when):
            if punch.event == IN_EVENT:
                if open_punch is not None:
                    report.unpaired.append(open_punch)
                open_punch = punch
            elif punch.event == OUT_EVENT:
                if open_punch is None:
                    report.unpaired.append(punch)
                    continue
                shifts.append((badge, open_punch.site, open_punch.when, punch.when))
                open_punch = None
        if open_punch is not None:
            report.unpaired.append(open_punch)
    return merge_close_pairs(shifts)


def merge_close_pairs(shifts):
    merged = []
    for badge, site, start, end in shifts:
        if merged and merged[-1][0] == badge:
            gap = (start - merged[-1][3]).total_seconds() / 60
            if 0 <= gap <= MERGE_MINUTES:
                merged[-1] = (badge, merged[-1][1], merged[-1][2], end)
                continue
        merged.append((badge, site, start, end))
    return merged


def to_timesheet(shifts, grades, centres, id_prefix="PA"):
    """Timesheet lines for paired shifts. ``grades`` and ``centres`` map badge -> grade / cost centre."""
    out = ["shift_id,employee,grade,clock_in,clock_out,site,cost_centre,break_min"]
    for number, (badge, site, start, end) in enumerate(shifts, 1):
        out.append(",".join([
            "%s%06d" % (id_prefix, number),
            badge_to_staff(badge),
            grades.get(badge, DEFAULT_GRADE),
            start.strftime("%Y-%m-%d %H:%M"),
            end.strftime("%Y-%m-%d %H:%M"),
            site,
            centres.get(badge, ""),
            str(DEFAULT_BREAK),
        ]))
    return out


def badge_to_staff(badge):
    digits = "".join(ch for ch in badge if ch.isdigit())
    return "E" + digits.lstrip("0").rjust(4, "0")


def convert(lines, grades, centres):
    report = AdapterReport()
    shifts = pair_punches(read_punches(lines, report), report)
    report.shifts = len(shifts)
    return to_timesheet(shifts, grades, centres), report


# --------------------------------------------------------------------------------- device errors
# Status codes the Paxton Net2 T&A terminals write into the punch log.
STATUS_CODES = {
    "P01": "badge expired",
    "P02": "tamper switch",
    "P03": "network down, buffering",
    "P04": "memory checksum error",
    "P05": "unknown badge",
    "P06": "finger not recognised",
    "P07": "clock battery low",
    "P08": "supervisor override",
    "P09": "buffer 90% full",
    "P10": "punch rejected: outside window",
    "P11": "badge not enrolled",
    "P12": "manual override",
    "P13": "door forced",
    "P14": "printer out of paper",
}

RETRYABLE = frozenset(["P09", "P08", "P04", "P07", "P05"])


def describe_status(code):
    return STATUS_CODES.get(code, "unknown status %s" % code)


def status_summary(lines):
    """{status code: count} for the status records (lines starting with '!') in a punch log."""
    counts = {}
    for raw in lines:
        if raw.startswith("!"):
            code = raw[1:].strip().split(" ", 1)[0]
            counts[code] = counts.get(code, 0) + 1
    return counts


def needs_engineer(counts):
    return sorted(code for code in counts if code not in RETRYABLE and counts[code] >= 3)


# ---------------------------------------------------------------------------------- clock drift
DRIFT_TOLERANCE_SECONDS = 60


def drift_correction(punches, reference_offsets):
    """Shift punch times by each terminal's measured clock drift (seconds, from the nightly sync)."""
    from datetime import timedelta
    corrected = []
    for punch in punches:
        offset = reference_offsets.get(punch.site, 0)
        if abs(offset) > DRIFT_TOLERANCE_SECONDS:
            punch = Punch(punch.badge, punch.event, punch.when - timedelta(seconds=offset), punch.site, punch.raw)
        corrected.append(punch)
    return corrected


# ------------------------------------------------------------------------- duplicate suppression
BOUNCE_SECONDS = 30


def suppress_bounces(punches):
    """Drop a punch repeated by the same badge with the same event within BOUNCE_SECONDS."""
    kept = []
    last = {}
    for punch in sorted(punches, key=lambda p: (p.badge, p.when)):
        key = (punch.badge, punch.event)
        previous = last.get(key)
        if previous is not None and (punch.when - previous.when).total_seconds() <= BOUNCE_SECONDS:
            continue
        last[key] = punch
        kept.append(punch)
    return kept


# ------------------------------------------------------------------------------- badge mapping
def load_badge_map(path):
    """{badge: (staff number, grade, cost centre)} from the site's badge register (CSV)."""
    mapping = {}
    with open(path, "r", encoding="utf-8") as handle:
        for number, raw in enumerate(handle, 1):
            raw = raw.strip()
            if not raw or raw.startswith("#") or number == 1:
                continue
            parts = [p.strip() for p in raw.split(",")]
            if len(parts) < 4:
                continue
            mapping[parts[0]] = (parts[1], parts[2].upper(), parts[3])
    return mapping


def convert_with_register(lines, register):
    grades = dict((badge, value[1]) for badge, value in register.items())
    centres = dict((badge, value[2]) for badge, value in register.items())
    report = AdapterReport()
    punches = suppress_bounces(read_punches(lines, report))
    shifts = pair_punches(punches, report)
    report.shifts = len(shifts)
    return to_timesheet(shifts, grades, centres), report


# ------------------------------------------------------------------------------ firmware matrix
FIRMWARE = {
    "4.7.8": "known punch drift",
    "5.8.13": "end of life",
    "4.7.19": "known punch drift",
    "5.6.0": "end of life",
    "5.5.10": "supported",
    "3.1.5": "known punch drift",
}
MINIMUM_FIRMWARE = "3.1.5"


def firmware_ok(version):
    return [int(p) for p in version.split(".")] >= [int(p) for p in MINIMUM_FIRMWARE.split(".")]


def outdated_terminals(inventory):
    """Terminal ids from an inventory {terminal id: firmware} running older firmware than the minimum."""
    return sorted(tid for tid, version in inventory.items() if not firmware_ok(version))


# --------------------------------------------------------------------------- missing out-punches
AUTO_CLOSE_HOURS = 14


def auto_close(report, assumed_minutes=480):
    """Shifts for unpaired in-punches, closed after an assumed length, for the supervisor to confirm."""
    from datetime import timedelta
    closed = []
    for punch in report.unpaired:
        if punch.event != IN_EVENT:
            continue
        closed.append((punch.badge, punch.site, punch.when, punch.when + timedelta(minutes=assumed_minutes)))
    return closed


def supervisor_sheet(closed):
    out = ["MISSING OUT-PUNCHES (%s)" % PRODUCT, "%-10s%-8s%-18s%-18s%s" % ("BADGE", "SITE", "IN", "ASSUMED OUT",
                                                                          "CONFIRM")]
    for badge, site, start, end in closed:
        out.append("%-10s%-8s%-18s%-18s%s" % (badge, site, start.strftime("%Y-%m-%d %H:%M"),
                                             end.strftime("%Y-%m-%d %H:%M"), "[ ]"))
    return out


# ------------------------------------------------------------------------------- archive format
def archive_record(badge, site, start, end):
    """Fixed-width archive record kept for six years (HMRC record keeping)."""
    return "%-10s%-6s%s%s" % (badge[:10], site[:6], start.strftime("%Y%m%d%H%M"), end.strftime("%Y%m%d%H%M"))


def archive(shifts):
    return [archive_record(*shift) for shift in shifts]


def read_archive(lines):
    from datetime import datetime
    shifts = []
    for raw in lines:
        if len(raw) < 40:
            continue
        badge = raw[0:10].strip()
        site = raw[10:16].strip()
        start = datetime.strptime(raw[16:28], "%Y%m%d%H%M")
        end = datetime.strptime(raw[28:40], "%Y%m%d%H%M")
        shifts.append((badge, site, start, end))
    return shifts
