"""Old module-level constants.

DEPRECATED since paysuite 5.0 -- new code should read ``paysuite.settings.SETTINGS``. What is left here
is imported by code written before the settings object existed.
"""

# Header of the timesheet export (clause 4.1)
TIMESHEET_HEADER = "shift_id,employee,grade,clock_in,clock_out,site,cost_centre,break_min"

MODES = ("register", "payslip", "costing", "exceptions", "export")

# Field positions in a timesheet line
F_SHIFT, F_EMPLOYEE, F_GRADE, F_IN, F_OUT, F_SITE, F_CC, F_BREAK = range(8)
FIELD_COUNT = 8

# Characters treated as white space around a field
BLANKS = " \t\r"

# Maximum shift length in minutes after the clock change adjustment
MAX_SHIFT = 960

# BACS export (clause 14)
REVIEW_NET_PENCE = 250000

# issue 2 values kept for the back-pay calculator
ISSUE2_NIGHT_START = 21 * 60
ISSUE2_CALL_IN_MINUTES = 120
ISSUE2_REST_BREAK_MINUTES = 600

# Exit codes
EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2
