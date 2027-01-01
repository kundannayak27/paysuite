#!/usr/bin/env python3
"""Compare two report files line by line, the way finance reconciles a parallel run.

    python3 tools/reconcile.py old_output.txt new_output.txt [--context N]

Money columns are compared as numbers where both lines have the same shape, so the summary says
"3 money differences totalling 1.27" instead of just "3 lines differ".
"""

import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from paysuite.util import textutil  # noqa: E402

MONEY = re.compile(r"-?\d{1,3}(?:,\d{3})*\.\d{2}")


def amounts(line):
    return [int(m.replace(",", "").replace(".", "")) for m in MONEY.findall(line)]


def shape(line):
    return MONEY.sub("#", line)


class Reconciliation(object):
    def __init__(self, old_lines, new_lines):
        self.old = old_lines
        self.new = new_lines
        self.differences = []
        self.money_delta = 0
        self.money_lines = 0

    def run(self):
        for index in range(max(len(self.old), len(self.new))):
            a = self.old[index] if index < len(self.old) else None
            b = self.new[index] if index < len(self.new) else None
            if a == b:
                continue
            self.differences.append((index + 1, a, b))
            if a is not None and b is not None and shape(a) == shape(b):
                delta = sum(y - x for x, y in zip(amounts(a), amounts(b)))
                if delta:
                    self.money_lines += 1
                    self.money_delta += delta
        return self

    def summary(self):
        out = []
        if not self.differences:
            out.append("outputs are identical")
            return out
        out.append("%s differ" % textutil.plural(len(self.differences), "line"))
        if self.money_lines:
            sign = "-" if self.money_delta < 0 else ""
            whole, frac = divmod(abs(self.money_delta), 100)
            out.append("%s with money differences totalling %s%d.%02d" % (
                textutil.plural(self.money_lines, "line"), sign, whole, frac))
        return out

    def detail(self, limit=20):
        out = []
        for number, a, b in self.differences[:limit]:
            out.append("line %d:" % number)
            out.append("  - %s" % ("<missing>" if a is None else a))
            out.append("  + %s" % ("<missing>" if b is None else b))
        if len(self.differences) > limit:
            out.append("... %d more" % (len(self.differences) - limit))
        return out


def read_lines(path):
    with open(path, "rb") as handle:
        return handle.read().decode("latin-1").splitlines()


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        sys.stderr.write("usage: reconcile.py OLD NEW\n")
        return 2
    rec = Reconciliation(read_lines(args[0]), read_lines(args[1])).run()
    for line in rec.summary() + rec.detail():
        print(line)
    return 1 if rec.differences else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
