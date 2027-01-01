"""In-memory audit trail.

Each run records what it did here. The payroll scheduler used to collect the trail through the
``PAYSUITE_AUDIT`` hook; the scheduler was retired, so the trail is now only read by the tests.
"""

import time

_TRAIL = []
MAX_ENTRIES = 1000


def record(event, **details):
    if len(_TRAIL) >= MAX_ENTRIES:
        del _TRAIL[0]
    _TRAIL.append((time.time(), event, dict(details)))


def entries(event=None):
    return [entry for entry in _TRAIL if event is None or entry[1] == event]


def last(event=None):
    found = entries(event)
    return found[-1] if found else None


def clear():
    del _TRAIL[:]
