# paysuite 6.0

Timesheet, pay and reporting to PS-27 (issue 3).

    python3 cli.py <register|payslip|costing|exceptions|export> <timesheet.csv>

Exit status 0 = nothing to report, 1 = rejected lines (or exceptions found), 2 = file not processed.

## Layout

- `cli.py` - command line; applies the settings profile for the issue in force (`settings.ACTIVE_PROFILE`)
- `settings.py`, `constants.py` - numbers used by the rules (see the note in each about which modules read which)
- `intake/` - reading and validating timesheets, merging punches
- `calc/`, `premiums/`, `gradepay/` - the pay engine
- `reports/`, `bacs/` - the five report modes
- `sitecfg/` - site local agreements
- `compat/` - issue 2 code still kept for back-pay reruns
- `integrations/`, `regional/`, `rota/`, `leave/`, `yearend/`, `allocation/` - tools used around payroll; not part of the report modes
- `tools/` - helpdesk and reconciliation scripts

`tools/helpdesk.py clauses` prints where each clause is implemented (last reviewed for the issue 2 -> 3 upgrade).

## Tests

    cd /app && python3 -m unittest discover -s paysuite/tests -t .

Takes a minute or two. `tests/data` holds golden timesheets with the outputs reviewed at go-live.
A few tests are known to be flaky (ticket PAY-2291).
