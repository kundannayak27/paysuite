"""Holiday accrual and holiday pay.

Modules, roughly in the order they were written:

    legacy2016   the first accrual sheet (2016), kept for the old year-end comparison
    constants    rates, limits and method names
    util         small helpers shared by the rest
    contracts    contract records and the contract file reader
    leaveyear    leave year boundaries per contract
    weeks        pay-week buckets built from pay lines
    methods      accrual methods (12.07%, pro-rata days, annualised)
    reference    the 52-week reference period and holiday pay rates
    carryover    carry-over rules
    rolledup     rolled-up holiday pay for legacy contracts
    audit        consistency checks
    ledger       accrual ledgers
    statements   leave statements
    rollover     year-end balance rollover
    journals     adjustment journals
    bridge       adapters from the pay engine records
    textio       readers for the history and request files
"""

__all__ = [
    "legacy2016", "constants", "util", "contracts", "leaveyear", "weeks", "methods", "reference",
    "carryover", "rolledup", "audit", "ledger", "statements", "rollover", "journals", "bridge", "textio",
]
