"""Shared run context and small helpers for the command modules.

The context is built once in main and handed to every command function as its second argument.
Command functions return an exit status: 0 fine, 1 nothing to do / not found, 2 bad input,
3 refused (permission, cancelled, locked).
"""

import datetime
import sys

from paysuite.admin import perms
from paysuite.admin import tablefmt
from paysuite.core import dates

EXIT_OK = 0
EXIT_MISSING = 1
EXIT_BAD = 2
EXIT_REFUSED = 3


class AdminError(Exception):
    """A problem to show the user as 'error: ...' and exit 2."""

    def __init__(self, message, status=EXIT_BAD):
        Exception.__init__(self, message)
        self.status = status


class Context(object):
    def __init__(self, store, config, user, history, out=None, err=None, today=None):
        self.store = store
        self.config = config
        self.user = user
        self.history = history
        self.out = out or sys.stdout
        self.err = err or sys.stderr
        self.today = today
        self.style = config.get("session", "style")
        self.width = config.getint("session", "width", 100)
        self.assume_yes = False
        self.read_only_command = False

    # ---- output ----------------------------------------------------------------------------

    def say(self, text=""):
        self.out.write(text + "\n")

    def say_lines(self, lines):
        for line in lines:
            self.say(line)

    def warn(self, text):
        self.err.write("warning: %s\n" % text)

    def table(self, headers, rows, aligns=None):
        self.say_lines(tablefmt.render(headers, rows, aligns, self.style, self.width))

    # ---- identity / permission -------------------------------------------------------------

    def role(self):
        return perms.lookup_role(self.store.load("users"), self.user)

    def check(self, action):
        return perms.require(self.store.load("users"), self.user, action)

    def needs_confirmation(self):
        if self.assume_yes:
            return False
        return self.config.getbool("safety", "confirm", True)

    # ---- dates -----------------------------------------------------------------------------

    def today_day(self):
        """Today as a day ordinal (the ``--today`` global option overrides it for re-runs of old
        sessions)."""
        if self.today is not None:
            return self.today
        return datetime.date.today().toordinal()


def parse_day(text):
    """Day ordinal for 'YYYY-MM-DD', or None."""
    if text is None:
        return None
    stamp = dates.parse_stamp(text.strip() + " 00:00")
    if stamp is None:
        return None
    return dates.day_of(stamp)


def need_day(text, what="date"):
    day = parse_day(text)
    if day is None:
        raise AdminError("%s %r is not a date (use YYYY-MM-DD)" % (what, text))
    return day


def is_yes(answer):
    """Interpret what someone typed at a confirmation prompt. Anything but a plain yes is a no."""
    if answer is None:
        return False
    return answer.strip().lower() in ("y", "yes")


def split_list(text):
    """'MAN1, MAN2 lhr' -> ['MAN1', 'MAN2', 'LHR']; empty text gives []."""
    if not text:
        return []
    out = []
    for piece in text.replace(",", " ").split():
        piece = piece.strip().upper()
        if piece and piece not in out:
            out.append(piece)
    return out


def describe_day(day):
    """'2023-03-06 Mon'."""
    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    return "%s %s" % (dates.day_text(day), names[dates.weekday(day)])


def need_text(value, what, maxlen=60):
    value = (value or "").strip()
    if not value:
        raise AdminError("%s must not be empty" % what)
    if len(value) > maxlen:
        raise AdminError("%s is too long (%d characters, limit %d)" % (what, len(value), maxlen))
    if "|" in value:
        raise AdminError("%s must not contain '|'" % what)
    return value
