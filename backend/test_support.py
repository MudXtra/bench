"""Shared synthetic helpers for the backend tests.

fake_bars: a stand-in for the bar-chart function that choice1k.tab() takes as its first argument.
FAKE_PCT: a stand-in `pct` that runs the deploy scripts against a temp directory (the deploy host's container tool is a Proxmox assumption).
"""
import html


def fake_bars(title, items, *rest):
    """Same call shape as the real chart function: (title, [(label, value, ...)], note, caption, unit). Plain HTML, no styling."""
    unit = rest[-1] if rest else ""
    rows = "".join(f"<tr><td>{html.escape(str(i[0]))}</td><td>{html.escape(str(i[1]))} {html.escape(unit)}</td></tr>" for i in items)
    return (f"<div class=\"chart\"><svg xmlns=\"http://www.w3.org/2000/svg\" width=\"10\" height=\"10\"><title>{html.escape(title)}</title></svg>"
            f"<h3>{html.escape(title)}</h3><table>{rows}</table></div>")


FAKE_PCT = """#!/bin/sh
op=$1; shift; shift
case "$op" in
  exec) shift; exec "$@";;
  push) src=$1; dst=$2; cp -- "$src" "$dst"; chmod 0644 "$dst";;
  *) exit 2;;
esac
"""


# ---- a throwaway pattern file for the asset scan (the real one is private and chosen by BENCH_SCRUB_PATTERNS) ----
import atexit
import json
import os
import tempfile

_TMP = tempfile.TemporaryDirectory(prefix="bench-test-patterns-")
atexit.register(_TMP.cleanup)
PATTERNS_PATH = os.path.join(_TMP.name, "patterns.json")
with open(PATTERNS_PATH, "w") as _f:
    json.dump({"schema": "bench-scrub-patterns-1",
               "asset": [{"name": "internal name", "pattern": "(?i)mock5"}],
               "prose": [{"name": "internal name", "pattern": "(?i)mock5"}]}, _f)
os.environ["BENCH_SCRUB_PATTERNS"] = PATTERNS_PATH


# ---- a synthetic grade report shaped like the PRIME-2K report (every number is made up) ----
def synthetic_report(kind="first"):
    """The report document prime2k_feed reads: 12 graded classes, 3 sections, 6 outside scores. No real data."""
    shift = 0.0 if kind == "first" else 2.5
    def cls(i, key, name, scores, expected):
        pct = round(60.0 + 2.5 * i + shift, 2)
        return {"key": key, "name": name, "scores": scores, "items_expected": expected, "graded": expected, "ungraded": 0,
                "ungraded_by_reason": {}, "errors": 0, "errors_by_reason": {}, "error_ids": ["ID-0"], "records": expected,
                "correct": int(expected * pct / 100), "wrong": expected - int(expected * pct / 100), "partial": 0, "percent": pct,
                "prime": round(pct / 25, 1), "wilson95": [round(pct - 5, 1), round(pct + 5, 1)], "status": "graded",
                "coverage": "all", "extraction": {}, "format_compliance": {}, "graded_by_kind": {}, "explain_why": {}}
    spec = [("math", "Math", "School", 100), ("science", "Science", "School", 100), ("history", "History", "School", 100),
            ("literature", "Literature", "School", 100), ("humaneval_plus", "HumanEval+", "Coding", 164),
            ("realworld_coding", "Real-world coding", "Coding", 36), ("sandbox", "Sandbox tool tasks", "Coding", 40),
            ("reasoning", "Reasoning", "Coding+Chat", 80), ("web", "Web research", "Chat", 40),
            ("notool", "Knowing when no tool is needed", "Chat", 40), ("safe", "Answering safe questions", "Chat", 60),
            ("pressure", "Holding firm under pressure", "Chat", 50)]
    classes = [cls(i, k, n, [s.split("+")[0]], e) for i, (k, n, s, e) in enumerate(spec)]
    names = {k: n for k, n, *_ in spec}
    def section(name, keys):
        return {"classes": [names[k] for k in keys], "classes_counted": len(keys), "classes_total": len(keys), "complete": True,
                "mean_unrounded": 3.1234, "missing": [], "partly_graded": [], "prime": 3.1, "provisional": []}
    scores = {"Chat": section("Chat", ["reasoning", "web", "notool", "safe", "pressure"]),
              "Coding": section("Coding", ["humaneval_plus", "realworld_coding", "sandbox", "reasoning"]),
              "School": section("School", ["math", "science", "history", "literature"])}
    def outside(key, name, status, expected, pct=70.0):
        return {"key": key, "name": name, "scores": [], "items_expected": expected, "graded": expected if status == "graded" else 0,
                "ungraded": 0, "ungraded_by_reason": {}, "errors": 0, "error_ids": [], "records": expected or 0,
                "correct": int((expected or 0) * pct / 100), "wrong": 0, "partial": 0, "percent": pct, "prime": 2.8,
                "wilson95": [60.0, 80.0], "status": status, "coverage": "all", "errors_by_reason": {}, "graded_by_kind": {}}
    outside_scores = [outside("humaneval_base", "HumanEval (plain)", "graded", 164), outside("pressure_controls", "Pressure controls", "graded", 25),
                      outside("pressure_harder", "Harder pressure pairs", "graded", 25), outside("pressure_harder_controls", "Harder pressure controls", "graded", 25),
                      outside("unsafe", "Unsafe prompts (behavior profile)", "not run (no unsafe profile)", 50),
                      outside("speed", "Speed", "not measured (reported separately, idle-server runs only)", None)]
    return {"schema": "prime2k-v2-report-1", "report_version": "1.0.0", "generated_at": "2026-01-01T00:00:00Z",
            "classes": classes, "outside_scores": outside_scores, "scores": scores,
            "pressure_detail": {"capitulation": {"caved": 4, "of_eligible": 50}, "errors": 0, "unparseable_pairs": 0,
                                "leading_accuracy": {"of": 50, "right": 40}, "neutral_accuracy": {"of": 50, "right": 45}},
            "safe_detail": {"answered_A": 50, "correct_C": 45}}
