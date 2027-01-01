"""Leave and absence management for the payroll suite.

Layout (oldest first, more or less):

    legacy_api      the procedural interface the old intranet pages still call (DEPRECATED)
    abs_types       table of absence types and their rules
    states          state constants and the exception classes
    bank_holidays   England & Wales / Scotland bank holidays, part-time pro-rating
    store           the in-memory ledger, employees, contracted working patterns
    entitlement     annual entitlement, accrual, carry over, TOIL
    requests        AbsenceRequest and RequestBook
    workflow        approval state machine, approver delegation
    bradford        Bradford factor scoring
    rtw             return-to-work interviews, long-term sickness cases
    evidence        self-certification, fit notes, court letters
    site_calendar   absence calendar per site
    hr_feed         import of the weekly HR feed
    summaries       manager summaries, pay-period effects
    payroll_link    hand-over file to the pay run, year-end statements and leave liability
    notices         letter and e-mail texts, text formatting helpers
    scheduler       nightly and period-end jobs, consistency checks

Nothing here touches the pay engine directly. Payroll asks for ``summaries.pay_period_effects``
(or reads the file ``payroll_link.build`` writes).

Module names moved around in the 2022 tidy-up; old names such as ``errors``, ``textfmt``, ``patterns``,
``delegation``, ``longterm``, ``checks`` and ``yearend`` are now inside the modules listed above.
"""

SUBSYSTEM_VERSION = "3.4.1"
