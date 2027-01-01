"""State constants for absence requests.

These are plain strings because they end up in the HR feed export and in the audit trail, and the
old intranet compared them with ``==`` against literals. Do not turn them into an Enum.
"""

# --- request life cycle ------------------------------------------------------------------------
DRAFT = "DRAFT"
SUBMITTED = "SUBMITTED"
QUERIED = "QUERIED"        # manager has asked the employee a question
APPROVED = "APPROVED"
REJECTED = "REJECTED"
CANCEL_REQ = "CANCEL_REQ"  # employee asked to cancel something already approved
CANCELLED = "CANCELLED"
TAKEN = "TAKEN"            # the days are in the past and nobody cancelled them
LAPSED = "LAPSED"          # never decided and the start date went by

ALL_STATES = (DRAFT, SUBMITTED, QUERIED, APPROVED, REJECTED, CANCEL_REQ, CANCELLED, TAKEN, LAPSED)

# states in which the days still count against the entitlement
HOLDING = frozenset([SUBMITTED, QUERIED, APPROVED, CANCEL_REQ, TAKEN])

# states that count as time actually off for the Bradford calendar and the pay effects
OFF_STATES = frozenset([APPROVED, CANCEL_REQ, TAKEN])

FINAL_STATES = frozenset([REJECTED, CANCELLED, TAKEN, LAPSED])

# --- who acts ----------------------------------------------------------------------------------
ROLE_EMPLOYEE = "EMP"
ROLE_MANAGER = "MGR"
ROLE_HR = "HR"
ROLE_SYSTEM = "SYS"

# --- RTW interview -----------------------------------------------------------------------------
RTW_NOT_NEEDED = 0
RTW_DUE = 1
RTW_BOOKED = 2
RTW_DONE = 3
RTW_OVERDUE = 4
RTW_WAIVED = 5

RTW_NAMES = {
    RTW_NOT_NEEDED: "not needed",
    RTW_DUE: "due",
    RTW_BOOKED: "booked",
    RTW_DONE: "done",
    RTW_OVERDUE: "overdue",
    RTW_WAIVED: "waived",
}

# --- day parts ---------------------------------------------------------------------------------
FULL_DAY = "F"
AM_ONLY = "A"
PM_ONLY = "P"

DAY_PART_FRACTION = {FULL_DAY: 100, AM_ONLY: 50, PM_ONLY: 50}   # per cent of a day

# --- sources -----------------------------------------------------------------------------------
SRC_INTRANET = "INTRANET"
SRC_HRFEED = "HRFEED"
SRC_MANAGER = "MANAGER"
SRC_PAYROLL = "PAYROLL"


def state_name(state):
    """Readable name for reports. Unknown states come back upper-cased unchanged."""
    names = {
        DRAFT: "Draft", SUBMITTED: "Awaiting approval", QUERIED: "Query raised", APPROVED: "Approved",
        REJECTED: "Rejected", CANCEL_REQ: "Cancellation requested", CANCELLED: "Cancelled",
        TAKEN: "Taken", LAPSED: "Lapsed",
    }
    return names.get(state, str(state).upper())

# ============================================================================================
# Exceptions
# (was errors.py; moved here when the package was tidied)
# ============================================================================================
# Exceptions raised by the absence package.
#
# Kept in one place since the 2020 tidy-up; before that every module defined its own and the
# intranet code had to catch five different things.


class AbsenceError(Exception):
    """Base class. Catch this if you do not care which rule was broken."""

    code = "ABS000"

    def __init__(self, message="", **details):
        Exception.__init__(self, message)
        self.message = message
        self.details = details

    def __str__(self):
        if self.details:
            bits = ", ".join("%s=%r" % (k, self.details[k]) for k in sorted(self.details))
            return "%s [%s] (%s)" % (self.message, self.code, bits)
        return "%s [%s]" % (self.message, self.code)


class UnknownAbsenceType(AbsenceError):
    code = "ABS010"


class BadDateRange(AbsenceError):
    code = "ABS011"


class OverlapError(AbsenceError):
    code = "ABS020"


class EntitlementError(AbsenceError):
    """Not enough leave left. ``details['short']`` is the shortfall in hours*100."""

    code = "ABS030"


class IllegalTransition(AbsenceError):
    code = "ABS040"


class NotAuthorised(AbsenceError):
    code = "ABS041"


class FeedError(AbsenceError):
    code = "ABS050"


class RtwError(AbsenceError):
    code = "ABS060"
