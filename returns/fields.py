"""Field format tables for the submission validator.

Each entry in FORMATS is  name -> (kind, argument, message).  ``kind`` picks the checker in
``_CHECKERS``.  Nothing here knows about XML.  The messages are what the clerk sees, so they
are written in plain words; the code in ``submission_validate`` adds the element path.

2016: UTR and PAYE reference checks added.
2019: employee address lines relaxed (up to four lines, the postcode is optional on a leaver).
2021: 'NINO' accepts the temporary TN number for new starters, see TEMP_NINO.
"""

import re

# letters never used as the first or second letter of a National Insurance number
_BAD_FIRST = "DFIQUV"
_BAD_SECOND = "DFIOQUV"
_BAD_PREFIXES = ("BG", "GB", "NK", "KN", "TN", "NT", "ZZ")

NINO_RE = re.compile(r"^[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z][0-9]{6}[A-D]$")
TEMP_NINO_RE = re.compile(r"^TN[0-9]{6}[A-D]?$")
POSTCODE_RE = re.compile(r"^[A-Z]{1,2}[0-9][0-9A-Z]? ?[0-9][A-Z]{2}$")
EMPLOYER_REF_RE = re.compile(r"^[0-9]{3}/[A-Z0-9]{1,10}$")
ACCOUNTS_OFFICE_RE = re.compile(r"^[0-9]{3}P[A-Z][0-9]{8}[0-9X]?$")
UTR_RE = re.compile(r"^[0-9]{10}$")
GENDER_VALUES = ("M", "F")
YES_NO = ("yes", "no")

PAY_FREQUENCIES = ("W1", "W2", "W4", "M1", "M3", "M6", "MA", "IR", "IO")
# our own codes -> RTI codes
FREQUENCY_FROM_LOCAL = {"W": "W1", "F": "W2", "4W": "W4", "M": "M1"}


def _is_nino(value, arg):
    if not NINO_RE.match(value):
        return False
    return value[:2] not in _BAD_PREFIXES


def _is_temp_nino(value, arg):
    return bool(TEMP_NINO_RE.match(value))


def _is_regex(value, arg):
    return bool(arg.match(value))


def _is_choice(value, arg):
    return value in arg


def _is_length(value, arg):
    low, high = arg
    return low <= len(value) <= high


def _is_money(value, arg):
    # RTI money is a decimal with at most two places, optional minus when the field allows it
    allow_minus, ceiling = arg
    body = value
    if body.startswith("-"):
        if not allow_minus:
            return False
        body = body[1:]
    parts = body.split(".")
    if len(parts) > 2 or not parts[0].isdigit():
        return False
    if len(parts) == 2 and (not parts[1].isdigit() or len(parts[1]) > 2):
        return False
    return float(body) <= ceiling


def _is_isodate(value, arg):
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        return False
    y, m, d = value[:4], value[5:7], value[8:]
    if not (y.isdigit() and m.isdigit() and d.isdigit()):
        return False
    if not (1 <= int(m) <= 12) or not (1 <= int(d) <= 31):
        return False
    return 1900 <= int(y) <= 2099


def _is_taxcode(value, arg):
    from paysuite.returns.taxcodes import parse_code

    try:
        parse_code(value)
    except ValueError:
        return False
    return True


def _is_name(value, arg):
    # letters, space, hyphen, apostrophe, full stop.  A lone apostrophe is not a name.
    if value.strip("'. -") == "":
        return False
    for ch in value:
        if not (ch.isalpha() or ch in " -'."):
            return False
    return True


_CHECKERS = {
    "nino": _is_nino,
    "tempnino": _is_temp_nino,
    "regex": _is_regex,
    "choice": _is_choice,
    "length": _is_length,
    "money": _is_money,
    "isodate": _is_isodate,
    "taxcode": _is_taxcode,
    "name": _is_name,
}

FORMATS = {
    "nino": ("nino", None, "National Insurance number is not in a valid format"),
    "temp_nino": ("tempnino", None, "temporary number must be TN plus six digits"),
    "postcode": ("regex", POSTCODE_RE, "postcode not recognised"),
    "employer_ref": ("regex", EMPLOYER_REF_RE, "PAYE reference must look like 123/AB45678"),
    "accounts_office_ref": ("regex", ACCOUNTS_OFFICE_RE, "Accounts Office reference is wrong"),
    "utr": ("regex", UTR_RE, "UTR is ten digits"),
    "gender": ("choice", GENDER_VALUES, "gender must be M or F"),
    "yes_no": ("choice", YES_NO, "must be yes or no"),
    "frequency": ("choice", PAY_FREQUENCIES, "payment frequency not one of the RTI list"),
    "forename": ("length", (1, 35), "forename must be 1 to 35 characters"),
    "surname": ("length", (1, 35), "surname must be 1 to 35 characters"),
    "address_line": ("length", (1, 35), "address line must be 1 to 35 characters"),
    "pay": ("money", (False, 9999999.99), "pay must be a positive amount of at most two decimals"),
    "pay_signed": ("money", (True, 9999999.99), "amount must have at most two decimals"),
    "date": ("isodate", None, "date must be YYYY-MM-DD"),
    "tax_code": ("taxcode", None, "tax code not recognised"),
    "person_name": ("name", None, "name has characters HMRC will not take"),
    "payroll_id": ("length", (1, 35), "payroll id must be 1 to 35 characters"),
}


def check(format_name, value):
    """Return None when ``value`` fits the named format, else the message to show."""
    entry = FORMATS.get(format_name)
    if entry is None:
        raise KeyError("no such field format: %s" % format_name)
    kind, arg, message = entry
    if value is None:
        return "missing value"
    text = str(value)
    if _CHECKERS[kind](text, arg):
        return None
    return message


def check_all(pairs):
    """pairs: iterable of (path, format_name, value).  Returns list of (path, message)."""
    problems = []
    for path, name, value in pairs:
        msg = check(name, value)
        if msg is not None:
            problems.append((path, msg))
    return problems


def pence_text(pence):
    """RTI amount text for integer pence: 1234 -> '12.34', -5 -> '-0.05'."""
    sign = "-" if pence < 0 else ""
    pence = abs(pence)
    return "%s%d.%02d" % (sign, pence // 100, pence % 100)


def pence_from_text(text):
    """Inverse of pence_text.  Raises ValueError for anything pence_text would not write."""
    text = text.strip()
    neg = text.startswith("-")
    if neg:
        text = text[1:]
    if "." in text:
        pounds, frac = text.split(".")
        if len(frac) == 1:
            frac += "0"
        if len(frac) != 2:
            raise ValueError("bad amount %r" % text)
    else:
        pounds, frac = text, "00"
    if not (pounds.isdigit() and frac.isdigit()):
        raise ValueError("bad amount %r" % text)
    value = int(pounds) * 100 + int(frac)
    return -value if neg else value


def normalise_nino(raw):
    """Upper-case and strip spaces.  Returns None for an empty value."""
    if raw is None:
        return None
    cleaned = "".join(raw.split()).upper()
    return cleaned or None


def nino_suffix_ok(nino):
    # the suffix letter is A-D; some old records carry a blank, treated as 'A' by the clerk
    return len(nino) == 9 and nino[-1] in "ABCD"


def split_name(full):
    """'Jane A Smith' -> ('Jane', 'A', 'Smith').  Single word names come back as surname only."""
    words = full.split()
    if not words:
        return ("", "", "")
    if len(words) == 1:
        return ("", "", words[0])
    if len(words) == 2:
        return (words[0], "", words[1])
    return (words[0], " ".join(words[1:-1]), words[-1])
