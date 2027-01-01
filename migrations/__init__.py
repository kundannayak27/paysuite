"""One-off data migrations.

Payroll has changed the shape of its stored data more often than anybody likes. Each change was done
once, by a script, on a Friday afternoon, and the script was kept because audit asked for it and
because the same sort of change always comes round again.

Every module here is named ``mYYYY_MM_what.py`` and has three functions:

    describe()      one paragraph saying what the migration does and what it assumes
    plan(rows)      the changes it WOULD make, as a list; nothing is touched
    apply(rows)     the migrated rows (the input is not modified)

``rows`` is either a list of dicts (one per line of the file, keys from the header) or the CSV text
itself. Text in gives text out. No migration opens a file; the caller reads and writes.

The runner registry is in ``registry`` and the dry run printer in ``report``. Run them in date order
unless you know better. The ledger (``ledger``) is the record of what has been applied to which store.

Maintained by whoever is on payroll systems this year. Ask before deleting anything in here.
"""

# Newest first. Keep in step with registry.ENTRIES.
LATEST = "2024-06-staff-blocks"
SUITE_ISSUE = 3
