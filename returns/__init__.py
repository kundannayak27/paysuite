"""Statutory payroll returns (RTI style submissions, forms and year end).

Records only: nothing in this package talks to a network. A submission is built as XML text,
validated against the tables in ``submission_validate`` and recorded in the ledger so a
resubmission can be told apart from a first send.  The gateway upload was done by hand from the
ledger file by the payroll clerk, and still is.

Layout, oldest first:

    legacy_rti      1.x  (2013)  the original procedural FPS writer, kept for the old callers
    fields          field format tables
    periods         tax year / week / month arithmetic and the statutory calendar
    taxcodes        tax code handling and NI category letters
    studentloan     student loan plans
    fps_builder     full payment submission builder classes (2015 on), message batching
    eps_builder     employer payment summary
    submission_validate
    correlation     correlation ids and resubmission handling
    ledger          submission records
    corrections     later FPS that put right an accepted one
    starters        starter and leaver forms (text), tax code and loan notices
    yearend         year to date accumulation, opening balances
    p60             year end certificates (text), deductions working sheet
    reconcile       submitted totals against the payroll, exception worklist
    summary         glue used by the period close, employer scheme registry
    cli_returns     clerk's command line, with the training sample data
"""

RETURNS_VERSION = "4.3"
