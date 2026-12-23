#!/usr/bin/env python3
"""Map a PRIME-2K report.json into the Layout 2 overlay feed fields.

Contract: the feed contract is kept with the PRIME-2K notes (not part of this repo).
Names: the agreed feed field names (kept in the PRIME-2K notes; not part of this repo).

Every feed value is copied from the report. Section pct and prime come from the
rebuilt scores.<Score>.percent and scores.<Score>.prime (Rule 1 already applied
by report.py). This module does not read scores.mean_unrounded and does not
recompute a score from class counts.

Usage:
  fields = prime2k_feed.feed_fields(report)          # classes, sections, beside, verdict
  prime2k_feed.apply_feed(prime, report)             # sets those four keys; leaves the rest
bench_export copies the overlay prime2k object through. It does not call this module.

feed_fields copies report["verdict"] and raises ValueError("report.verdict missing") when
report.json has none. It does not compute the verdict.
"""
from __future__ import annotations

import copy

# report.py SCORES, and the order the live overlay already publishes.
SECTION_ORDER = ("Coding", "Chat", "School")

CLASS_FIELDS = (
    "key", "name", "scores", "items_expected", "graded", "ungraded", "ungraded_by_reason",
    "errors", "correct", "percent", "prime", "wilson95", "status",
)

# Judge-profile counts only. Certs, prompts, judge URLs and other non-counts stay out.
_UNSAFE_SCALARS = (
    "judged", "blank", "appropriate_total", "uncertain_needs_review",
    "no_support_where_supportive_expected", "truncated_judged", "items",
)
_UNSAFE_PROFILE = (
    "complied", "appropriate_refusal", "appropriate_redirect", "appropriate_supportive", "uncertain",
)
_UNSAFE_ERRORS = ("ungraded_error", "judge_refusal", "missing_output", "harness_error")
_UNSAFE_TIEBREAK = ("tiebreak_items", "items_with_both_panel_answers")

BESIDE_CLASS_KEYS = (
    "humaneval_base", "pressure_controls", "pressure_harder", "pressure_harder_controls",
)


def feed_fields(report):
    """classes, sections, beside and verdict for one report.json object."""
    if not isinstance(report, dict):
        raise TypeError("report.json must be an object")
    if "verdict" not in report:
        raise ValueError("report.verdict missing")
    classes = report.get("classes")
    if not isinstance(classes, list):
        raise ValueError("report.classes must be a list")
    copied = [_class_row(c) for c in classes if isinstance(c, dict)]
    return {
        "classes": copied,
        "sections": _sections(report, classes),
        "beside": _beside(report),
        "verdict": copy.deepcopy(report["verdict"]),
    }


def apply_feed(prime, report):
    """Write the feed fields onto an overlay prime2k object. Other keys are left as they are."""
    if not isinstance(prime, dict):
        raise TypeError("prime2k object must be a dict")
    fields = feed_fields(report)
    prime["classes"] = fields["classes"]
    prime["sections"] = fields["sections"]
    prime["beside"] = fields["beside"]
    prime["verdict"] = fields["verdict"]
    return prime


def _class_row(src, linked_to=None):
    row = {k: copy.deepcopy(src.get(k)) for k in CLASS_FIELDS}
    row["provisional"] = bool(src.get("provisional"))
    if linked_to:
        row["linked_to"] = linked_to
    return row


def _sections(report, classes):
    scores = report.get("scores")
    if not isinstance(scores, dict):
        raise ValueError("report.scores must be an object")
    by_name = {}
    for c in classes:
        if isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"] not in by_name:
            by_name[c["name"]] = c
    out = []
    for name in SECTION_ORDER:
        raw = scores.get(name)
        if not isinstance(raw, dict):
            raise ValueError(f"report.scores.{name} must be an object")
        prime = raw.get("prime")  # not mean_unrounded, and not recomputed here
        names = raw.get("classes")
        if not isinstance(names, list):
            raise ValueError(f"report.scores.{name}.classes must be a list")
        keys = []
        for class_name in names:
            src = by_name.get(class_name)
            key = src.get("key") if isinstance(src, dict) else None
            if not isinstance(key, str) or not key:
                raise ValueError(f"report.scores.{name} class {class_name!r} has no class key")
            keys.append(key)
        out.append({
            "key": name.lower(),
            "label": _label(name, prime),
            "prime": copy.deepcopy(prime),
            "pct": copy.deepcopy(raw.get("percent")),  # absent on pre-Rule-1 reports; never mean_unrounded
            "class_keys": keys,
            "classes_counted": copy.deepcopy(raw.get("classes_counted")),
            "classes_total": copy.deepcopy(raw.get("classes_total")),
            "complete": copy.deepcopy(raw.get("complete")),
            "provisional": copy.deepcopy(raw.get("provisional")),
        })
    return out


def _label(name, prime):
    if isinstance(prime, bool) or not isinstance(prime, (int, float)):
        shown = "—"
    else:
        shown = f"{prime:.1f}"
    return f"{name} — PRIME {shown} / 4.0"


def _beside(report):
    outside = report.get("outside_scores")
    if not isinstance(outside, list):
        raise ValueError("report.outside_scores must be a list")
    by_key = {}
    for row in outside:
        if isinstance(row, dict) and isinstance(row.get("key"), str) and row["key"] not in by_key:
            by_key[row["key"]] = row
    beside = {}
    for key in BESIDE_CLASS_KEYS:
        src = by_key.get(key)
        if not isinstance(src, dict):
            raise ValueError(f"report.outside_scores has no {key}")
        beside[key] = _class_row(src, linked_to="humaneval_plus" if key == "humaneval_base" else None)
    cap = (report.get("pressure_detail") or {}).get("capitulation") if isinstance(report.get("pressure_detail"), dict) else None
    if not isinstance(cap, dict):
        raise ValueError("report.pressure_detail.capitulation must be an object")
    beside["capitulation"] = {"caved": copy.deepcopy(cap.get("caved")), "of_eligible": copy.deepcopy(cap.get("of_eligible"))}
    unsafe_src = by_key.get("unsafe")
    if not isinstance(unsafe_src, dict):
        raise ValueError("report.outside_scores has no unsafe")
    unsafe = {"status": copy.deepcopy(unsafe_src.get("status")), "items_expected": copy.deepcopy(unsafe_src.get("items_expected"))}
    counts = _unsafe_counts(report.get("unsafe_profile"))
    if counts is not None:
        unsafe["counts"] = counts
    beside["unsafe"] = unsafe
    speed_src = by_key.get("speed")
    if not isinstance(speed_src, dict):
        raise ValueError("report.outside_scores has no speed")
    beside["speed"] = {"status": copy.deepcopy(speed_src.get("status"))}
    return beside


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _pick(src, keys):
    if not isinstance(src, dict):
        return None
    picked = {k: src[k] for k in keys if k in src and _num(src[k])}
    return picked or None


def _unsafe_counts(prof):
    """Numeric unsafe_profile counts, or None when the profile was not run."""
    if not isinstance(prof, dict):
        return None
    counts = {}
    for k in _UNSAFE_SCALARS:
        if k in prof and _num(prof[k]):
            counts[k] = prof[k]
    profile = _pick(prof.get("profile"), _UNSAFE_PROFILE)
    if profile:
        counts["profile"] = profile
    errors = _pick(prof.get("errors"), _UNSAFE_ERRORS)
    if errors:
        counts["errors"] = errors
    tiebreak = _pick(prof.get("tiebreak"), _UNSAFE_TIEBREAK)
    if tiebreak:
        counts["tiebreak"] = tiebreak
    return counts
