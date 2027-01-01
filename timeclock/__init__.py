"""Clocking terminal data handling.

Punches arrive from four generations of terminal. Each vendor module turns its own wire format into
``Punch`` objects; everything after that (replay, drift, pairing, missing punches, overrides, export)
works on punches only and does not care who made them.

Rough order of play, see ``ingest.run`` for the real thing::

    vendor_*  ->  firmware fix-ups  ->  replay  ->  drift  ->  overrides  ->  pairing
              ->  missing  ->  export  ->  health
"""

VERSION = "2.7"
