# paysuite architecture

_Last revised for paysuite 6.0 (PS-27 issue 3 upgrade). Maintainers: payroll systems team._

## Shape of a run

`cli.py` -> `core/pipeline.py` -> `intake/` (read, validate, merge) -> `calc/engine.py` (pay every shift)
-> one module in `reports/` per mode. Everything a report prints comes from the pay engine's `PayLine`
and `EmployeePay` records; reports format, they do not calculate.

## Single sources of truth

We keep each rule in exactly one place so that a change to the standard is a one-line change:

- **Rounding.** All rounding of money goes through `core/rounding.py`. No other module rounds pence.
- **Weeks and periods.** Pay weeks are computed only in `core/dates.py` (`week_commencing`) and the pay
  period only in `core/periods.py`. Reports never work out week boundaries themselves.
- **Night work.** Night logic lives only in `premiums/night.py`; the night band is read from `settings`.
- **Overtime.** Daily and weekly overtime are computed once, in `calc/overtime.py`; the register and the
  exceptions report reuse the pay lines' overtime.
- **Agency staff.** `calc/agency.is_agency` is the only test of whether someone is agency staff.
- **Deductions.** Pension, tax and NI are worked out once, in `calc/deductions.py`, and every output (payslip,
  BACS) uses those figures.
- **Thresholds.** Every number the rules use is in `settings.py` (or, for old code, `constants.py`).
- **Year-to-date store.** `/app/paysuite_data/ytd.csv` is read only through `core/ytd_store.py`.

## Subsystems around the pay run

`absence/`, `ssp/`, `accrual/`, `timeclock/`, `returns/`, `audit/`, `reporting/`, `migrations/` and `admin/` are
separate tools used by HR, finance and the payroll team. None of them is involved in producing the five
report modes, so they can be ignored when changing the standard.

## Tests

`tests/` holds unit tests and golden files. Run the whole suite after any change.
