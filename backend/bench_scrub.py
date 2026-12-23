"""A small, generic scanner for two kinds of text the Bench shows next to its scores. It is a heuristic screen: it REPORTS, it
never edits or hides anything.

  asset checks   run on pages that models built (raw HTML, decoded variants of it, and the text the capture recorded).
  prose checks   run on short notes the operator writes. A note must pass the prose checks AND the asset checks.

Two kinds of rule:

  built in       generic and safe to publish: secret-shaped strings ("secret-like") and home-folder style paths
                 ("internal path"). They are the same on every install.
  your own       anything that only makes sense for one site (host names, people, product code names, private words) is
                 NOT in this repo. It lives in a pattern file you keep outside the repo; BENCH_SCRUB_PATTERNS names it.

Pattern file (JSON; see backend/scrub-patterns.example.json):

  {"schema": "bench-scrub-patterns-1",
   "asset": [{"name": "internal name", "pattern": "<regex>"}],
   "prose": [{"name": "internal name", "pattern": "<regex>"}]}

"asset" patterns run on pages and on notes; "prose" patterns run on notes only. Put `(?i)` in a pattern for a case-blind match.

Fail closed: asking for the checks while BENCH_SCRUB_PATTERNS is unset, unreadable or malformed raises ScrubConfigError. The
exporter asks before every live shipment, so a missing or broken file stops the shipment instead of shipping unscanned.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ENV = "BENCH_SCRUB_PATTERNS"
SCHEMA = "bench-scrub-patterns-1"
# The check names the scan reports. Your own file may use any name; these three are the ones the report expects.
ASSET_SCRUB = ("secret-like", "internal path", "internal name")


class ScrubConfigError(Exception):
    """The pattern file is not configured, not readable, or not valid."""


def _build(*parts):
    return "".join(parts)


# Built in, generic. The long prefixes are built from pieces so this file never holds a string a secret scanner would flag.
_SECRET_LIKE = [
    _build(r"-----BEGIN [A-Z ]*PRIV", r"ATE KEY-----"),
    _build(r"\bAK", r"IA[0-9A-Z]{16}\b"),
    _build(r"\bgh[pousr]", r"_[A-Za-z0-9]{30,}"),
    _build(r"\bgithub_", r"pat_[A-Za-z0-9_]{20,}"),
    _build(r"\bs", r"k-[A-Za-z0-9_-]{20,}"),
    _build(r"\bxo", r"x[abprs]-[A-Za-z0-9-]{10,}"),
    _build(r"\bey", r"J[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"),
    _build(r"\bo", r"p://\S{6,}"),
    r"(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d|bearer)\b[\"'\s]*[:=][\"'\s]*[A-Za-z0-9/+_.=-]{12,}",
    r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}",
]
_INTERNAL_PATH = [
    r"(?<![\w.])/(?:home|Users|root|mnt|srv)/[A-Za-z0-9._-]+(?:/|\b)",
    r"(?i)\b[A-Z]:\\Users\\[A-Za-z0-9._ -]+",
]
GENERIC = {"secret-like": _SECRET_LIKE, "internal path": _INTERNAL_PATH}


def _compile(name, pattern, where):
    """One entry. Messages say which entry (by position) and what is wrong; they never quote the name, the pattern or the engine's text."""
    if not isinstance(name, str) or not name.strip() or not isinstance(pattern, str) or not pattern:
        raise ScrubConfigError(f"{ENV}: {where} needs a non-empty name and pattern")
    try:
        return name.strip(), re.compile(pattern)
    except (re.error, RecursionError, OverflowError, MemoryError):
        raise ScrubConfigError(f"{ENV}: {where} is not a valid regular expression") from None


def load_patterns(path=None):
    """(asset checks, prose checks), each a list of (name, compiled regex), from the file named by BENCH_SCRUB_PATTERNS (or `path`).
    Raises ScrubConfigError when it is unset, missing, unreadable, not valid JSON, or not the expected shape. The messages are meant
    for logs: they name the setting and the position of the problem, never the file's path or any pattern text."""
    path = path or os.environ.get(ENV)
    if not path:
        raise ScrubConfigError(f"{ENV} is not set (see backend/config.example.env)")
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ScrubConfigError(f"{ENV} points at a file that does not exist") from None
    except (OSError, ValueError, RecursionError):
        raise ScrubConfigError(f"{ENV} file cannot be read or is not JSON") from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ScrubConfigError(f"{ENV} file is not a {SCHEMA} object")
    out = {}
    for section in ("asset", "prose"):
        entries = data.get(section)
        if not isinstance(entries, list):
            raise ScrubConfigError(f"{ENV}: {section!r} must be a list (it may be empty)")
        out[section] = []
        for i, e in enumerate(entries):
            if not isinstance(e, dict):
                raise ScrubConfigError(f"{ENV}: {section}[{i}] is not an object")
            out[section].append(_compile(e.get("name"), e.get("pattern"), f"{section}[{i}]"))
    return out["asset"], out["prose"]


def _generic():
    return [(name, re.compile(p)) for name, pats in GENERIC.items() for p in pats]


def asset_checks(path=None):
    """[(name, compiled regex)] to run on a model-built page: the built-in checks plus the file's "asset" entries."""
    asset, _prose = load_patterns(path)
    return _generic() + asset


def note_checks(path=None):
    """[(name, compiled regex)] for a note: the asset checks plus the file's "prose" entries."""
    asset, prose = load_patterns(path)
    return _generic() + asset + prose


def hits(text, checks):
    """Sorted names of the checks that match `text` (each name once)."""
    return sorted({name for name, rx in checks if rx.search(text)})


def require_config(path=None):
    """Raise ScrubConfigError unless the pattern file loads. Called before a live shipment."""
    load_patterns(path)
