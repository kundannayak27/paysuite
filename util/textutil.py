"""Text helpers used by the tools and the old reports, and a small memoisation helper."""

import functools


def ljust(text, width):
    return "%-*s" % (width, text)


def rjust(text, width):
    return "%*s" % (width, text)


def columns(values, widths, aligns):
    """Join values into fixed-width columns. ``aligns`` is a string of 'l'/'r' per column."""
    parts = []
    for value, width, align in zip(values, widths, aligns):
        parts.append(ljust(value, width) if align == "l" else rjust(value, width))
    return "".join(parts)


def underline(text, char="-"):
    return [text, char * len(text)]


def boxed(lines, char="*"):
    width = max([len(line) for line in lines] + [0])
    out = [char * (width + 4)]
    for line in lines:
        out.append("%s %-*s %s" % (char, width, line, char))
    out.append(char * (width + 4))
    return out


def side_by_side(left, right, gap=4):
    width = max([len(line) for line in left] + [0])
    out = []
    for index in range(max(len(left), len(right))):
        a = left[index] if index < len(left) else ""
        b = right[index] if index < len(right) else ""
        out.append("%-*s%s%s" % (width, a, " " * gap, b))
    return out


def first_difference(a_lines, b_lines):
    """Index of the first line that differs, or None when the lists are equal."""
    for index, (a, b) in enumerate(zip(a_lines, b_lines)):
        if a != b:
            return index
    if len(a_lines) != len(b_lines):
        return min(len(a_lines), len(b_lines))
    return None


def plural(count, word, suffix="s"):
    return "%d %s%s" % (count, word, "" if count == 1 else suffix)


# Used to be wrapped round core.dates.parse_stamp; removed in 6.0 (the cache kept whitespace variants
# apart). Still used by the tools.
def memoise(limit=4096):
    def wrap(func):
        store = {}

        @functools.wraps(func)
        def inner(*args):
            try:
                return store[args]
            except KeyError:
                pass
            value = func(*args)
            if len(store) >= limit:
                store.clear()
            store[args] = value
            return value

        inner.cache = store
        return inner

    return wrap
