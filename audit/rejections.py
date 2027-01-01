"""Rejected-line entries as printed on the payroll register (PS-27 clause 10.4).

The register's REJECTED section is the audit evidence that a line was not paid, so its wording is owned
here with the other audit texts.
"""


def register_entry(rejection):
    return "  line {0}: {1}".format(rejection.line, rejection.reason)
