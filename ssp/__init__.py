"""Statutory sick pay (SSP) for the paysuite payroll.

Written by Payroll Systems 2014-2017, extended with each tax-year rate change, partly refactored in
2019 (entitlement, earnings).  Nothing in here is called by the main pay engine: absence is assessed
after the pay run closes and the result is keyed into the next period as a PayLine-like adjustment
by the payroll clerk (see ``ssp.ledger``).

Module map
    dayutil      date helpers (day ordinals, py2-era idioms kept)
    taxyear      tax year arithmetic
    rates        SSP weekly rates and lower earnings limits by tax year
    patterns     work patterns and qualifying days
    incapacity   periods of incapacity for work (spells, PIWs)
    linking      linked periods (8 weeks) and entitlement already used
    earnings     average weekly earnings and the LEL test
    entitlement  waiting days, daily rate, 28 week maximum
    fitnotes     fit notes and self certification
    forms        SSP1 and leaver statements (text)
    schemes      company sick pay on top of SSP
    ledger       claim state machine and payment ledger
    loader       reading absence / pattern / pay history lines
    casework     puts the above together for one employee
    reports      SSP reports
    accruals     period-end accrual of SSP and company sick pay
    checks       data checks on feeds and cases
    batch        month-end run
    pence        integer money helpers
    legacy_v1    the 2014 calculator, kept for the old month-end job
"""

__version__ = "3.4.1"
