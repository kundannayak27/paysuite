"""Config file loader for the admin tool.

The file is plain ini.  Lookup order for the file itself: the --config option, the PAYADMIN_CONF
environment variable, ./payadmin.ini, then ~/.payadmin.ini.  Nothing is an error if the file is
missing -- the office runs it from a memory stick half the time.
"""

import configparser
import os

DEFAULTS = {
    "store": {
        "root": "payadmin-store",
        "backup_keep": "5",
        "lock_wait": "0",
    },
    "history": {
        "file": "",
        "max_lines": "2000",
        "log_reads": "no",
    },
    "session": {
        "user": "",
        "style": "plain",
        "width": "100",
    },
    "export": {
        "delimiter": ",",
        "crlf": "yes",
        "money_as": "pence",
        "bom": "no",
    },
    "safety": {
        "confirm": "yes",
        "max_bulk": "25",
    },
}

TRUE_WORDS = ("1", "yes", "true", "on", "y")
FALSE_WORDS = ("0", "no", "false", "off", "n", "")

STYLES = ("plain", "grid", "tsv", "compact")


class ConfigError(Exception):
    pass


class Config(object):
    """Thin wrapper so the rest of the tool never touches configparser directly."""

    def __init__(self, data, source=None):
        self._data = data
        self.source = source

    def get(self, section, key, fallback=None):
        sec = self._data.get(section)
        if sec is None:
            return fallback
        return sec.get(key, fallback)

    def getint(self, section, key, fallback=0):
        raw = self.get(section, key)
        if raw is None or raw == "":
            return fallback
        try:
            return int(raw)
        except ValueError:
            raise ConfigError("[%s] %s: %r is not a whole number" % (section, key, raw))

    def getbool(self, section, key, fallback=False):
        raw = self.get(section, key)
        if raw is None:
            return fallback
        low = raw.strip().lower()
        if low in TRUE_WORDS:
            return True
        if low in FALSE_WORDS:
            return False
        raise ConfigError("[%s] %s: %r is not yes/no" % (section, key, raw))

    def sections(self):
        return sorted(self._data)

    def items(self, section):
        return sorted(self._data.get(section, {}).items())

    def set(self, section, key, value):
        self._data.setdefault(section, {})[key] = str(value)


def _fresh_defaults():
    copy = {}
    for name, body in DEFAULTS.items():
        copy[name] = dict(body)
    return copy


def candidate_paths(explicit=None, environ=None):
    """The places we look for a config file, in order. ``explicit`` wins and is the only one used."""
    if explicit:
        return [explicit]
    if environ is None:
        environ = os.environ
    found = []
    from_env = environ.get("PAYADMIN_CONF")
    if from_env:
        found.append(from_env)
    found.append(os.path.join(".", "payadmin.ini"))
    home = environ.get("HOME") or environ.get("USERPROFILE")
    if home:
        found.append(os.path.join(home, ".payadmin.ini"))
    return found


def find_config_path(explicit=None, environ=None):
    for path in candidate_paths(explicit, environ):
        if os.path.isfile(path):
            return path
    return None


def load_config(path=None, environ=None):
    """Read the config file (if any) over the defaults and return a Config."""
    data = _fresh_defaults()
    chosen = find_config_path(path, environ)
    if path and chosen is None:
        # asked for a file by name and it is not there: that one IS an error
        raise ConfigError("config file not found: %s" % path)
    if chosen is None:
        return Config(data, None)
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str.lower
    try:
        with open(chosen, "r", encoding="utf-8") as handle:
            parser.read_file(handle)
    except (OSError, configparser.Error) as exc:
        raise ConfigError("cannot read %s: %s" % (chosen, exc))
    for name in parser.sections():
        body = data.setdefault(name, {})
        for key, value in parser.items(name):
            body[key] = value.strip()
    cfg = Config(data, chosen)
    problems = check_config(cfg)
    if problems:
        raise ConfigError("%s: %s" % (chosen, "; ".join(problems)))
    return cfg


def check_config(cfg):
    """Return a list of problem strings. Empty list means fine."""
    problems = []
    for section, key in (("store", "backup_keep"), ("history", "max_lines"), ("session", "width"),
                         ("safety", "max_bulk"), ("store", "lock_wait")):
        try:
            value = cfg.getint(section, key)
        except ConfigError as exc:
            problems.append(str(exc))
            continue
        if value < 0:
            problems.append("[%s] %s must not be negative" % (section, key))
    for section, key in (("history", "log_reads"), ("export", "crlf"), ("export", "bom"),
                         ("safety", "confirm")):
        try:
            cfg.getbool(section, key)
        except ConfigError as exc:
            problems.append(str(exc))
    style = cfg.get("session", "style")
    if style not in STYLES:
        problems.append("[session] style %r not one of %s" % (style, "/".join(STYLES)))
    money_as = cfg.get("export", "money_as")
    if money_as not in ("pence", "pounds"):
        problems.append("[export] money_as must be pence or pounds")
    delim = cfg.get("export", "delimiter")
    if delim is None or len(delim) != 1:
        problems.append("[export] delimiter must be one character")
    return problems


def render_config(cfg):
    """Text of the effective settings, as it would be written back to a file."""
    lines = []
    for section in cfg.sections():
        lines.append("[%s]" % section)
        for key, value in cfg.items(section):
            lines.append("%s = %s" % (key, value))
        lines.append("")
    return "\n".join(lines)


def write_config(cfg, path):
    """Write the effective settings to ``path``. Only called from the 'config write' command."""
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("; payadmin settings, written by 'config write'\n")
        handle.write(render_config(cfg))


# ---------------------------------------------------------------------------------------------
# old key=value files (no [sections]).  The 2018 release read these; two sites still have one.
# Kept so 'maint import-old-conf' can turn them into the new layout.  Do not extend.
# ---------------------------------------------------------------------------------------------

OLD_KEYS = {
    "STORE": ("store", "root"),
    "HIST": ("history", "file"),
    "USER": ("session", "user"),
    "WIDTH": ("session", "width"),
    "CONFIRM": ("safety", "confirm"),
}


def read_old_style(path):
    found = {}
    with open(path, "r", encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip().upper()
            if key in OLD_KEYS:
                found[OLD_KEYS[key]] = value.strip().strip('"')
    return found


def apply_old_style(cfg, found):
    for (section, key), value in sorted(found.items()):
        if value.upper() in ("Y", "N") and section == "safety":
            value = "yes" if value.upper() == "Y" else "no"
        cfg.set(section, key, value)
    return cfg
