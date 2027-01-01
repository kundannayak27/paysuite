"""DEPRECATED procedural interface for the old intranet (absence.asp pages, 2011 vintage).

Do not use from new code. Everything here is a thin wrapper over the classes in the rest of the
package, except where noted. The pages call these functions with strings and expect strings or small
tuples back; the return codes are the old numeric ones:

    0 ok          1 bad date          2 unknown staff
    3 unknown type 4 overlap          5 no leave left
    6 not allowed  9 anything else

Dates are DD/MM/YYYY. Hours come back as strings with two decimals. The module keeps ONE ledger in a
module global -- the intranet process loads it once at start up via ``setLedger``. That is why none
of these functions take a ledger argument.

Retirement plan: the intranet is due to go with the 2023 HR system change (see PAY-1187). Until then
nothing in here may change behaviour.
"""

import warnings

from paysuite.absence import abs_types, bank_holidays, bradford, entitlement, states, workflow
from paysuite.absence.states import (AbsenceError, BadDateRange, EntitlementError, IllegalTransition,
                                     NotAuthorised, OverlapError, UnknownAbsenceType)
from paysuite.absence.requests import RequestBook
from paysuite.absence.store import Ledger, parse_day
from paysuite.absence.notices import hours_text
from paysuite.core.dates import day_text

RC_OK = 0
RC_BAD_DATE = 1
RC_NO_STAFF = 2
RC_BAD_TYPE = 3
RC_OVERLAP = 4
RC_NO_LEAVE = 5
RC_NOT_ALLOWED = 6
RC_OTHER = 9

_LEDGER = None
_TODAY = None          # set by setToday(); None means "do not check notice"
_warned = set()


def _deprecated(name):
    # warn once per function per process, otherwise the intranet log fills up
    if name in _warned:
        return
    _warned.add(name)
    warnings.warn("paysuite.absence.legacy_api.%s is deprecated" % name, DeprecationWarning, stacklevel=3)


def setLedger(ledger):
    global _LEDGER
    _LEDGER = ledger


def getLedger():
    global _LEDGER
    if _LEDGER is None:
        _LEDGER = Ledger()
    return _LEDGER


def setToday(ddmmyyyy):
    """Used by the nightly page so 'today' does not depend on the server clock."""
    global _TODAY
    _TODAY = _uk_date(ddmmyyyy)
    return _TODAY


def _uk_date(text):
    """DD/MM/YYYY (or DD-MM-YYYY) to an ordinal, None if it is not one."""
    if text is None:
        return None
    t = str(text).strip().replace("-", "/")
    return parse_day(t)


def _uk_text(day):
    iso = day_text(day)
    return "%s/%s/%s" % (iso[8:10], iso[5:7], iso[0:4])


def _rc_for(exc):
    if isinstance(exc, UnknownAbsenceType):
        return RC_BAD_TYPE
    if isinstance(exc, BadDateRange):
        return RC_BAD_DATE
    if isinstance(exc, OverlapError):
        return RC_OVERLAP
    if isinstance(exc, EntitlementError):
        return RC_NO_LEAVE
    if isinstance(exc, (NotAuthorised, IllegalTransition)):
        return RC_NOT_ALLOWED
    return RC_OTHER


def bookLeave(empno, kind, fromDate, toDate, halfFirst="", halfLast=""):
    """Book and submit a request. Returns (rc, request id or message)."""
    _deprecated("bookLeave")
    led = getLedger()
    first = _uk_date(fromDate)
    last = _uk_date(toDate)
    if first is None or last is None:
        return RC_BAD_DATE, "bad date"
    if led.employee(empno) is None:
        return RC_NO_STAFF, "unknown staff number"
    pf = {"AM": states.AM_ONLY, "PM": states.PM_ONLY}.get(halfFirst.upper(), states.FULL_DAY)
    pl = {"AM": states.AM_ONLY, "PM": states.PM_ONLY}.get(halfLast.upper(), states.FULL_DAY)
    book = RequestBook(led)
    flow = workflow.Workflow(led, book, _TODAY)
    try:
        req = book.build(empno, kind, first, last, pf, pl, states.SRC_INTRANET)
        flow.submit(req, empno)
    except AbsenceError as exc:
        return _rc_for(exc), exc.message
    return RC_OK, req.rid


def approveLeave(mgrno, rid):
    """Approve as the line manager. Returns (rc, message)."""
    _deprecated("approveLeave")
    led = getLedger()
    req = led.find(rid)
    if req is None:
        return RC_OTHER, "no such request"
    flow = workflow.Workflow(led, RequestBook(led), _TODAY)
    try:
        flow.approve(req, mgrno)
    except AbsenceError as exc:
        return _rc_for(exc), exc.message
    return RC_OK, "approved"


def rejectLeave(mgrno, rid, why):
    _deprecated("rejectLeave")
    led = getLedger()
    req = led.find(rid)
    if req is None:
        return RC_OTHER, "no such request"
    flow = workflow.Workflow(led, RequestBook(led), _TODAY)
    try:
        flow.reject(req, mgrno, why)
    except AbsenceError as exc:
        return _rc_for(exc), exc.message
    return RC_OK, "rejected"


def cancelLeave(empno, rid):
    """Employee withdraws a draft/pending request or asks to cancel an approved one."""
    _deprecated("cancelLeave")
    led = getLedger()
    req = led.find(rid)
    if req is None or req.employee != empno:
        return RC_OTHER, "no such request"
    flow = workflow.Workflow(led, RequestBook(led), _TODAY)
    try:
        if req.state == states.APPROVED:
            flow.request_cancel(req, empno)
            return RC_OK, "cancellation requested"
        flow.withdraw(req, empno)
        return RC_OK, "withdrawn"
    except AbsenceError as exc:
        return _rc_for(exc), exc.message


def leaveLeft(empno, year):
    """Hours left as 'nnn.nn', or '' for an unknown employee."""
    _deprecated("leaveLeft")
    led = getLedger()
    if led.employee(empno) is None:
        return ""
    return hours_text(entitlement.balance(led, empno, int(year))["left"])


def leaveLeftDays(empno, year):
    """Old page wanted whole days at eight hours a day, truncated. Part-timers get the wrong answer
    from this (their day is not eight hours) -- the page says 'approx' next to it. Left as is."""
    _deprecated("leaveLeftDays")
    led = getLedger()
    if led.employee(empno) is None:
        return -1
    return entitlement.balance(led, empno, int(year))["left"] // 800


def isBankHoliday(ddmmyyyy, site="MAN1"):
    _deprecated("isBankHoliday")
    d = _uk_date(ddmmyyyy)
    if d is None:
        return False
    return bank_holidays.is_bank_holiday_at_site(d, site)


def listRequests(empno):
    """List of (id, type, from, to, hours, state) tuples, oldest first."""
    _deprecated("listRequests")
    led = getLedger()
    rows = []
    for r in sorted(led.requests_for(empno), key=lambda r: (r.first, r.rid)):
        rows.append((r.rid, r.type_code, _uk_text(r.first), _uk_text(r.last), hours_text(r.hours), r.state))
    return rows


def bradfordScore(empno, asAt=None):
    _deprecated("bradfordScore")
    led = getLedger()
    day = _uk_date(asAt) if asAt else _TODAY
    if day is None or led.employee(empno) is None:
        return -1
    return bradford.score(led, empno, day)


def typeList():
    """(code, name) pairs for the drop-down."""
    _deprecated("typeList")
    return [(c, abs_types.get_type(c).name) for c in abs_types.all_codes()]


def workingDaysBetween(empno, fromDate, toDate):
    """Working days (bank holidays excluded) in the range, or -1 when something is wrong."""
    _deprecated("workingDaysBetween")
    led = getLedger()
    emp = led.employee(empno)
    a, b = _uk_date(fromDate), _uk_date(toDate)
    if emp is None or a is None or b is None or b < a:
        return -1
    region = bank_holidays.region_for_site(emp.site)
    return bank_holidays.working_days_excluding_holidays(emp.pattern, a, b, region)


# ---------------------------------------------------------------------------------------------
# Own logic, not wrappers. These two predate the classes and are still what the 'quick book'
# page calls. TODO: move quick book onto bookLeave and delete.
# ---------------------------------------------------------------------------------------------

def quickDays(fromDate, toDate):
    """Calendar days inclusive, Monday-to-Friday only, no bank holidays, no pattern. Quick and wrong
    for part-timers by design: the page only uses it for the 'about N days' hint."""
    _deprecated("quickDays")
    a, b = _uk_date(fromDate), _uk_date(toDate)
    if a is None or b is None or b < a:
        return 0
    n = 0
    d = a
    from paysuite.core.dates import weekday
    while d <= b:
        if weekday(d) < 5:
            n += 1
        d += 1
    return n


def quickHours(empno, fromDate, toDate):
    """quickDays * 8 -- ignores the employee's pattern. See quickDays."""
    n = quickDays(fromDate, toDate)
    return "%d.00" % (n * 8)


# ---------------------------------------------------------------------------------------------
# Dead code. Nothing calls these since the 2020 move to calendar leave years but the intranet
# admin screen imports the module by name and I am not certain it never reaches them.
# ---------------------------------------------------------------------------------------------

def _oldYearStart(year):
    return _uk_date("01/04/%d" % year)


def _oldEntitlementDays(yearsService):
    # pre-2019 scheme: 20 days, 22 after three years, 25 after eight
    if yearsService >= 8:
        return 25
    if yearsService >= 3:
        return 22
    return 20


def _oldCarry(daysLeft):
    # used to be five days, then three, now see entitlement.CARRY_CAP
    return min(daysLeft, 3)


def reset():
    """For the intranet unit page. Drops the module ledger and the warn-once memory."""
    global _LEDGER, _TODAY
    _LEDGER = None
    _TODAY = None
    _warned.clear()
