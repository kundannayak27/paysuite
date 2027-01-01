"""Constants for holiday accrual and holiday pay.

Entitlement is held in MINUTES everywhere (like the old accruals report did). Days are converted
with the contract's own day length, see ``contracts.Contract.day_minutes``. Money is pence.
"""

# --- accrual methods ---------------------------------------------------------------------------
METHOD_PCT_HOURS = "PCT"        # 12.07% of hours worked
METHOD_PRO_RATA = "PRORATA"     # days a week x 5.6, pro rata for part years
METHOD_ANNUALISED = "ANNUAL"    # annualised hours contracts
METHOD_NONE = "NONE"            # rolled-up contracts accrue nothing

ALL_METHODS = (METHOD_PCT_HOURS, METHOD_PRO_RATA, METHOD_ANNUALISED, METHOD_NONE)

# 5.6 weeks of 52, expressed on hours worked: 5.6 / (52 - 5.6) = 12.07%
ACCRUAL_BP = 1207

# statutory entitlement, in tenths of a week; capped at 28 days
STATUTORY_TENTHS = 56
STATUTORY_CAP_DAYS = 28
# the first four of the 5.6 weeks are the "Directive" leave, the rest is "additional" leave
DIRECTIVE_TENTHS = 40

# --- reference period ----------------------------------------------------------------------------
REFERENCE_WEEKS = 52
# how far back we are prepared to look for 52 paid weeks (2 years)
LOOKBACK_WEEKS = 104
# element names that count as normal pay when working out a week's pay
REFERENCE_ELEMENTS = ("basic", "extra", "night_pay", "allowance")

# --- leave years -------------------------------------------------------------------------------------
YEAR_CALENDAR = "CAL"           # 1 January
YEAR_APRIL = "APR"              # 1 April
YEAR_TAX = "TAX"                # 6 April
YEAR_ANNIVERSARY = "ANNIV"      # start date of the contract
YEAR_CUSTOM = "MMDD"            # explicit month and day in the contract file

# --- carry-over -----------------------------------------------------------------------------------------
CARRY_NONE = "NONE"
CARRY_STATUTORY = "STAT"        # up to the additional leave only
CARRY_AGREED = "AGREED"         # up to a number of days agreed in writing
CARRY_SICK = "SICK"             # leave missed through sickness, 18 months
CARRY_C19 = "C19"             # 2020-21 regulation, no longer granted to new cases

DEFAULT_CARRY_DAYS = 5          # custom agreement default if the file leaves it blank
CARRY_EXPIRY_MONTHS = 3         # carried leave must be taken by the end of the third month
SICK_EXPIRY_MONTHS = 18

# --- ledger entry kinds -------------------------------------------------------------------------
K_ACCRUE = "ACC"
K_TAKEN = "TKN"
K_CARRY_OUT = "CFO"
K_CARRY_IN = "CFI"
K_EXPIRE = "EXP"
K_PAYOUT = "PAY"
K_ADJUST = "ADJ"
K_BOUGHT = "BUY"

KIND_NAMES = {
    K_ACCRUE: "accrued",
    K_TAKEN: "taken",
    K_CARRY_OUT: "carried out",
    K_CARRY_IN: "carried in",
    K_EXPIRE: "expired",
    K_PAYOUT: "paid out",
    K_ADJUST: "adjustment",
    K_BOUGHT: "bought",
}

# kinds that add to what the employee may still take
CREDIT_KINDS = frozenset([K_ACCRUE, K_CARRY_IN, K_BOUGHT])

# --- accounts for the journals -----------------------------------------------------------------------
ACCOUNT_PROVISION = "2210"      # holiday pay provision (balance sheet)
ACCOUNT_EXPENSE = "5410"        # holiday pay expense
ACCOUNT_PAYOUT = "2215"         # accrued holiday paid on leaving
ON_COST_PERCENT = 12            # employer on-cost loaded on the provision (settings.ON_COST)

DEFAULT_DAY_MINUTES = 480       # 8 hours, when a contract does not say
DEFAULT_WEEK_MINUTES = 2400     # 40 hours
