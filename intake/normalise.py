"""Text clean-up for timesheet fields (PS-27 clause 4.2.1).

The clocking terminals pad fields with spaces and tabs and, on the older units, send lower case.
Only ASCII letters are folded: the terminals cannot produce anything else, and folding other
characters would let a corrupt byte through as a valid code.
"""

from paysuite import constants


def strip(text):
    """Remove spaces, tabs and carriage returns from both ends."""
    return text.strip(constants.BLANKS)


def upper(text):
    """Upper-case ASCII a-z only."""
    return "".join(chr(ord(ch) - 32) if "a" <= ch <= "z" else ch for ch in text)


def is_digits(text):
    """Non-empty and made only of 0-9."""
    return text != "" and all("0" <= ch <= "9" for ch in text)


def is_alnum(text):
    """Only 0-9 and A-Z (an empty string passes; callers check the length)."""
    return all("0" <= ch <= "9" or "A" <= ch <= "Z" for ch in text)


def split_fields(line):
    """Split a timesheet line on commas and strip every field. Quotes are not special."""
    return [strip(field) for field in line.split(",")]


def is_blank(line):
    return strip(line) == ""
