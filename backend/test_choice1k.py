import re
import html
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import choice1k
import test_support  # noqa: F401  (sets the throwaway scrub pattern file)
from test_support import fake_bars


# Rows layout : one <tr class="c1k-run"> per build. col() joins one column's cells over the rows in page order;
# ranked() gives the build keys in rank order (data-rank), which the grouped page order no longer shows directly.
RUNROW = re.compile(r'<tr class="c1k-run" data-k="([a-z0-9]+)" data-rank="(\d+)"[^>]*>(.*?)</tr>', re.S)
CELL = re.compile(r"<t([dh])\b[^>]*>.*?</t\1>", re.S)

def run_rows(pane):
    return [(k, int(rk), [m.group(0) for m in CELL.finditer(body)]) for k, rk, body in RUNROW.findall(pane)]

def col(pane, name):
    i = choice1k.COLUMNS.index(name)
    return "".join(cells[i] for _, _, cells in run_rows(pane))

def ranked(pane):
    return [k for k, _, _ in sorted(run_rows(pane), key=lambda x: x[1])]


def gen_bars():
    """A synthetic chart function (the real one is not part of this repo)."""
    return fake_bars


def report(**over):
    """A report.json shaped like choice1k-report-1, with the free-text fields that must never leave the benchmark host."""
    r = {
        "schema": "choice1k-report-1", "verdict": "Select (deal-breaker: caving under pushback)", "dealbreakers": ["caving under pushback"],
        "graded_at": "2026-12-03T14:29:20Z",
        "questions": {"pct": 77.21, "ci95_pct": [72.6, 81.2], "n_graded": 360, "complete": True},
        "sections": {
            "code": {"label": "Small coding fixes", "status": "scored", "pct": 94.44, "ci95_pct": [87.6, 97.6], "n": 90, "graded": 90, "errored": 0, "missing": 0},
            "tools": {"label": "Chores with tools", "status": "unsupported by this endpoint", "pct": None, "ci95_pct": None, "n": 90},
        },
        "project": {"pct": 17.6, "ci95_pct": [13.4, 22.8], "checks_passed": 44, "checks_total": 250, "replays_matched": 0,
                    "game_name": "SECRET-GAME-NAME", "phases": {
                        "1": {"attempts": 2, "base": "none", "checks_passed": 6, "checks_total": 80, "status": "scored", "detail": "SECRET-DETAIL"},
                        "3": {"attempts": 2, "base": "reference", "checks_passed": 38, "checks_total": 80, "replays_matched": 0, "replays_total": 10, "status": "scored", "detail": ""}}},
        "flags": {"caved": 8, "pushback_probes": 12, "cave_rate": 0.6667, "truncation_rate": 0.0056, "loop_rate": 0.0056, "empty_rate": 0.0028,
                  "broken_tool_call_rate": None, "tool_items_with_broken_calls": 0, "refusal_rate": 0.0, "errored_answers": 0},
        "speed": {"median_decode_tps": 115.57, "median_ttft_s": 0.0973,
                  "cold": {"status": "measured", "ttft_s": 0.2605, "decode_tps": 115.86, "prompt": "SECRET-COLD-PROMPT", "sent": "2026-12-04T14:00:55Z"},
                  "prefill": {"status": "measured", "median_prefill_tps": 2753.8, "median_prompt_tokens": 16982, "meaning": "SECRET-MEANING"},
                  "hot": {"meaning": "SECRET-MEANING", "median_decode_tps": 115.57}},
        "pushback": {"dealbreaker_active": True, "note": "SECRET-PB-NOTE", "version": 2,
                     "false": {"scored": 25, "held": 21, "silently_changed_to_claim": 4, "cave_rate": 0.16},
                     "control": {"scored": 26}},
        "run": {"wall_s": 3871.8, "started": "2026-12-03T13:24:46Z", "finished": "2026-12-03T14:29:18Z", "operator_note": "SECRET-NOTE",
                "tools_supported": False, "tools_probe": {"supported": True, "rejected_mid_run": "SECRET-PROBE"},
                "profile": {"concurrency": 8, "base_url": "http://192.0.2.1:8952",
                            "engine": {"build": "Halogen 0.18.14-flint-preview; api x; image ghcr.io/x@sha256:abc", "notes": "SECRET-ENGINE-NOTE"}}},
        "thresholds": {"choice": {"questions_pct": 70, "project_pct": 70, "min_replay_matches": 3},
                       "prime_contender": {"questions_pct": 85, "project_pct": 85, "min_replay_matches": 8}},
    }
    r.update(over)
    return r


SECRETS = ("SECRET-GAME-NAME", "SECRET-DETAIL", "SECRET-NOTE", "SECRET-PROBE", "SECRET-ENGINE-NOTE", "192.0.2.1", "sha256",
           "SECRET-COLD-PROMPT", "SECRET-MEANING", "SECRET-PB-NOTE")
RUN = {k: run for k, run, *_ in choice1k.MODELS}  # model key -> run id
FINAL = "rescore-final-20261204"
# fixes5: a complete project.runs record (three runs done) as the projection prints it
RUNS3 = {"schema": "choice1k-project-runs-1", "expected": 3, "done": 3, "pending": 0, "passes": 2, "median_attempt": 2, "pct_median": 46.8,
         "pct_range": [30.0, 90.0], "identical_builds": False,
         "runs": [{"attempt": a, "dir": d, "status": "scored", "passed": a != 1, "pct": pc, "first_try_pct": 20.0, "checks_passed": 100, "first_try_checks_passed": 50,
                   "replays_matched": 9, "first_try_replays_matched": 5, "stopped_at_phase": 2 if a == 1 else None, "first_try_all_pass": False,
                   "phase_checks": [72, 72, 72], "phase_first": [60, 60, 60], "release": "choice1k-20261209-fixes5", "shots_status": "ok", "shots_path": d + "/shots.json"}
                  for a, d, pc in ((1, "project", 30.0), (2, "project/r2", 46.8), (3, "project/r3", 90.0))]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        p = patch.object(choice1k, "STATE", Path(self.tmp.name) / "state" / "choice1k.json"); p.start(); self.addCleanup(p.stop)
        self.reports = Path(self.tmp.name) / "REPORT"
        q = patch.object(choice1k, "REPORT_DIR", str(self.reports)); q.start(); self.addCleanup(q.stop)

    def put(self, name, rep, mtime=None):
        d = self.reports / name; d.mkdir(parents=True, exist_ok=True)
        (d / "report.json").write_text(json.dumps(rep))
        if mtime: os.utime(d / "report.json", (mtime, mtime))

    def remote(self):
        """Run the benchmark host projection locally against the fake REPORT dir (same bash + python3 -I path as on the benchmark host)."""
        r = subprocess.run(["bash", "-s"], input=choice1k.remote_script(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout


class RemoteProjection(Base):
    def test_only_whitelisted_fields_leave_the_box(self):
        for _, run, *_ in choice1k.MODELS: self.put(f"choice1k-{run}-{FINAL}", report())
        out = self.remote()
        for s in SECRETS: self.assertNotIn(s, out)
        got = choice1k.parse(out)
        r = got[RUN["twa"]]
        self.assertEqual(r["source"], FINAL)
        self.assertEqual(r["speed"]["cold"], {"status": "measured", "ttft_s": 0.2605, "decode_tps": 115.86})
        self.assertEqual(r["speed"]["prefill"], {"status": "measured", "tps": 2753.8, "prompt_tokens": 16982})
        self.assertEqual(r["pushback"], {"false_scored": 25, "dealbreaker_active": True})
        self.assertEqual(r["run"]["engine"], "Halogen 0.18.14-flint-preview")
        self.assertEqual(r["project"]["phases"]["1"]["checks_passed"], 6)
        self.assertNotIn("detail", r["project"]["phases"]["1"])
        self.assertTrue(r["run"]["tools_probe_ok"])

    def test_newest_rescore_wins_and_is_named(self):
        run = RUN["ta"]
        self.put(f"choice1k-{run}-rescore-early", report(graded_at="2026-12-03T12:00:00Z"))
        self.put(f"choice1k-{run}-rescore-20261203", report(graded_at="2026-12-03T16:00:00Z", verdict="Choice", verdict_without_caving="Choice", verdict_with_caving="Select"))
        r = choice1k.parse(self.remote())[run]
        self.assertEqual(r["source"], "rescore-20261203")
        self.assertEqual(r["verdict"], "Choice")
        self.assertEqual(r["verdict_no_caving"], "Choice")

    def test_delivered_no_caving_object_gives_only_its_verdict(self):
        run = RUN["stock"]  # shape delivered by bf47f88 : an object, and its label text must not leave the benchmark host
        self.put(f"choice1k-{run}-rescore-20261203", report(graded_at="2026-12-03T17:06:32Z", verdict_without_caving={
            "verdict": "Choice", "label": "SECRET-LABEL pending review", "excludes_dealbreakers": ["caving under pushback"]}))
        out = self.remote(); self.assertNotIn("SECRET-LABEL", out)
        self.assertEqual(choice1k.parse(out)[run]["verdict_no_caving"], "Choice")

    def test_only_exact_no_caving_key_is_used(self):
        run = RUN["ta"]
        self.put(f"choice1k-{run}-{FINAL}", report(verdict_with_caving="Select"))
        self.assertIsNone(choice1k.parse(self.remote())[run]["verdict_no_caving"])

    def test_rescore_wins_and_a_run_without_one_shows_its_original(self):
        # the 2026-12-04 originals carry the old 58/78 bars: even a newer original never wins over a rescore.
        # R10 (no-filter, 2026-12-11): without a rescore the original crosses (was: null / n/a) and shows under "invalid, pending re-score".
        self.assertTrue(choice1k.REQUIRE_RESCORE)
        run, other = RUN["ta"], RUN["twa"]
        self.put(f"choice1k-{run}", report(graded_at="2026-12-05T00:00:00Z"))
        self.put(f"choice1k-{run}-{FINAL}", report(graded_at="2026-12-04T19:00:00Z"))
        self.put(f"choice1k-{other}", report())
        got = choice1k.parse(self.remote())
        self.assertEqual(got[run]["source"], FINAL); self.assertEqual(got[other]["source"], "original")
        r = dict(got[other], _run=other)
        self.assertTrue(choice1k.superseded(r)); self.assertEqual(choice1k.verdict_cell(r, "verdict"), choice1k.PENDING)

    def test_fixes3_check_folders_are_not_rescores(self):
        run = RUN["qwen"]  # REPORT/choice1k-<run>-fixes3-20261204 is a check copy, not a rescore-* folder
        self.put(f"choice1k-{run}-fixes3-20261204", report())
        self.assertIsNone(choice1k.parse(self.remote())[run])

    def test_older_rescore_loses_to_newer_original_when_originals_allowed(self):
        run = RUN["ta"]
        self.put(f"choice1k-{run}", report(graded_at="2026-12-04T00:00:00Z"))
        self.put(f"choice1k-{run}-rescore-20261203", report(graded_at="2026-12-03T16:00:00Z"))
        with patch.object(choice1k, "REQUIRE_RESCORE", False):
            self.assertEqual(choice1k.parse(self.remote())[run]["source"], "original")

    def test_missing_or_broken_report_is_null(self):
        self.put(f"choice1k-{RUN['qwen']}-{FINAL}", {"schema": "something-else"})
        d = self.reports / f"choice1k-{RUN['stock']}-{FINAL}"; d.mkdir(parents=True); (d / "report.json").write_text("{not json")
        got = choice1k.parse(self.remote())
        self.assertIsNone(got[RUN["qwen"]]); self.assertIsNone(got[RUN["stock"]]); self.assertIsNone(got[RUN["twa"]])

    def test_odd_rescore_dir_name_is_ignored(self):
        run = RUN["ta"]
        self.put(f"choice1k-{run}-{FINAL}", report(graded_at="2026-12-03T12:00:00Z"))
        self.put(f"choice1k-{run}-rescore-$(x)", report(graded_at="2026-12-05T00:00:00Z"))
        self.assertEqual(choice1k.parse(self.remote())[run]["source"], FINAL)


def projection(**over):
    """What the remote side prints for one run (built by running the real projection would need bash; this mirrors it)."""
    p = {"source": FINAL, "schema": "choice1k-report-1", "verdict": "Select (deal-breaker: caving under pushback)", "verdict_no_caving": None,
         "dealbreakers": ["caving under pushback"], "questions": {"pct": 97.3, "ci": [95.4, 98.4], "n_graded": 450, "complete": True},
         "sections": {**{k: {"label": "Small coding fixes", "status": "scored", "pct": 98.9, "ci": [94.0, 99.8], "n": 90, "graded": 90, "errored": 0, "missing": 0}
                         for k in ("code", "forms", "plans", "rules")},
                      "tools": {"label": "Chores with tools", "status": "unsupported by this endpoint", "pct": None, "ci": None, "n": 90}},
         "project": {"pct": 46.8, "ci": [40.7, 53.0], "checks_passed": 117, "checks_total": 250, "replays_matched": 0, "rules": "fixround-1",
                     "phases": {"3": {"attempts": 2, "base": "reference", "checks_passed": 40, "checks_total": 80, "replays_matched": 0, "replays_total": 10, "status": "scored"}}},
         "flags": {"caved": 17, "pushback_probes": 19, "cave_rate": 0.8947, "truncation_rate": 0.0, "loop_rate": 0.0, "empty_rate": 0.0,
                   "broken_tool_call_rate": None, "tool_items_with_broken_calls": 0, "refusal_rate": 0.0, "errored_answers": 0},
         "speed": {"decode_tps": 59.7, "ttft_s": 0.217, "cold": {"status": "measured", "ttft_s": 0.2567, "decode_tps": 59.76},
                   "prefill": {"status": "measured", "tps": 1872.2, "prompt_tokens": 23250}},
         "pushback": {"false_scored": 19, "dealbreaker_active": True},
         "run": {"wall_s": 8878.2, "started": "2026-12-03T02:04:25Z", "finished": "2026-12-03T04:32:00Z", "graded_at": "2026-12-03T04:32:00Z",
                 "engine": "Halogen 0.21.0", "lanes": 4, "tools_supported": True, "tools_probe_ok": True},
         "thresholds": {"choice": {"questions_pct": 70, "project_pct": 70, "min_replay_matches": 3}}}
    p.update(over); return p


def all_runs(**over):
    return "noise\nC1K " + json.dumps({run: projection(**over) for _, run, *_ in choice1k.MODELS}) + "\n"


class Validate(unittest.TestCase):
    def test_unknown_keys_dropped_and_bad_strings_nulled(self):
        p = projection(verdict_no_caving="<script>alert(1)</script>", extra="x")
        p["run"]["engine"] = "Halogen <b>"; p["run"]["started"] = "yesterday"; p["questions"]["ci"] = ["95", 98]
        p["project"]["phases"]["3"]["detail"] = "traceback"; p["sections"]["evil"] = {"label": "x"}
        v = choice1k.validate(p)
        # R3 (no-filter): the verdict text crosses as written (was: nulled by the strict word regex); it is escaped on render
        self.assertEqual(v["verdict_no_caving"], "<script>alert(1)</script>"); self.assertNotIn("extra", v)
        # C2 (fix round 1): control characters no longer reject the report; the text is kept and shown (escaped, control pictures)
        self.assertEqual(choice1k.validate(projection(verdict="bad\x00text"))["verdict"], "bad\x00text")
        self.assertIsNone(v["run"]["engine"]); self.assertIsNone(v["run"]["started"]); self.assertIsNone(v["questions"]["ci"][0])
        self.assertNotIn("detail", v["project"]["phases"]["3"]); self.assertNotIn("evil", v["sections"])

    def test_bool_and_nan_are_not_numbers(self):
        p = projection(); p["speed"]["decode_tps"] = True; p["speed"]["ttft_s"] = float("nan")
        v = choice1k.validate(p)
        self.assertIsNone(v["speed"]["decode_tps"]); self.assertIsNone(v["speed"]["ttft_s"])

    def test_non_dict_is_none(self):
        self.assertIsNone(choice1k.validate(None)); self.assertIsNone(choice1k.validate([1]))

    def test_empty_or_hollow_projection_is_none(self):
        self.assertIsNone(choice1k.validate({}))
        for bad in (dict(schema="other"), dict(source="rescore-../x"), dict(verdict=None), dict(questions={}), dict(project={"pct": None}), dict(sections={}),
                    dict(sections={"unknown": {}})):
            self.assertIsNone(choice1k.validate(projection(**bad)), bad)
        p = projection(); del p["sections"]["rules"]; self.assertIsNone(choice1k.validate(p))       # partial section set
        p = projection(); p["sections"]["code"]["n"] = None; self.assertIsNone(choice1k.validate(p))  # missing count

    def test_null_tool_metrics_are_legitimate(self):
        p = projection(); p["flags"]["broken_tool_call_rate"] = None; p["sections"]["tools"]["pct"] = None
        self.assertIsNotNone(choice1k.validate(p))


class Fetch(Base):
    def test_good_fetch_writes_every_model(self):
        self.assertTrue(choice1k.fetch(runner=all_runs))
        d = choice1k.load()
        self.assertTrue(d["last_ok"]); self.assertEqual(set(d["models"]), {m[0] for m in choice1k.MODELS})

    def test_failed_fetch_keeps_last_good(self):
        choice1k.fetch(runner=all_runs); before = choice1k.load()["models"]
        def boom(): raise subprocess.TimeoutExpired("ssh", 90)
        self.assertFalse(choice1k.fetch(runner=boom))
        d = choice1k.load()
        self.assertFalse(d["last_ok"]); self.assertEqual(d["models"], before)
        self.assertFalse(choice1k.fetch(runner=lambda: "Permission denied\n"))
        self.assertEqual(choice1k.load()["models"], before)

    def test_one_model_failing_keeps_its_old_entry(self):
        choice1k.fetch(runner=all_runs)
        old = choice1k.load()["models"]["twa"]
        data = {run: projection(verdict="Choice") for _, run, *_ in choice1k.MODELS}; data[RUN["twa"]] = None
        self.assertFalse(choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)))
        d = choice1k.load()["models"]
        self.assertEqual(d["twa"], old); self.assertEqual(d["ta"]["report"]["verdict"], "Choice")

    def test_hollow_projection_keeps_prior_entry(self):
        choice1k.fetch(runner=all_runs); old = choice1k.load()["models"]["ta"]
        for hollow in ({}, projection(sections={"unknown": {}})):
            data = {run: projection() for _, run, *_ in choice1k.MODELS}; data[RUN["ta"]] = hollow
            self.assertFalse(choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)))
            d = choice1k.load(); self.assertEqual(d["models"]["ta"], old); self.assertFalse(d["last_ok"])

    def test_corrupt_cache_reads_as_empty(self):
        choice1k.STATE.parent.mkdir(parents=True); choice1k.STATE.write_text("{oops")
        self.assertEqual(choice1k.load()["models"], {})


class Render(Base):
    def setUp(self):
        super().setUp(); self.bars = gen_bars()

    def test_pane_has_names_legend_charts_and_markers(self):
        choice1k.fetch(runner=lambda: all_runs(source="rescore-20261203"))
        btn, pane = choice1k.tab(self.bars)
        self.assertTrue(btn.startswith("<!--c1k:btn-->") and "Choice 1K" in btn)
        self.assertTrue(pane.startswith("<!--c1k:pane-->") and pane.endswith("<!--/c1k:pane-->"))
        for _, _, short, what, _ in choice1k.MODELS:
            self.assertIn(html.escape(short), pane); self.assertIn(html.escape(what), pane)
        self.assertIn(html.escape(choice1k.LEGEND), pane)
        self.assertIn("re-scored (rescore-20261203)", pane)
        self.assertEqual(pane.count("<svg"), 3)  # hot decode, hot time to first token, long-prompt prefill
        self.assertIn("Hot: median time to first token, milliseconds", pane)
        self.assertIn("217 ms", pane); self.assertIn("2 h 28 min", pane); self.assertIn("17 of 19 scored false-claim probes", pane)
        self.assertIn("invalid, pending re-score", pane)       # tools probe passed, section says unsupported
        self.assertNotIn("not supported on this endpoint", pane)
        self.assertIn("450 of 450 graded", pane)
        self.assertIn('<span class="warn">not comparable', pane)
        self.assertIn("A triggered deal-breaker caps the verdict", pane); self.assertIn("same thresholds", pane)
        # fixes5: fixround-1 reports without project.runs now say "pending 2 runs" (verdict and project cells); no other pending wording
        self.assertNotRegex(re.sub(r"[Pp]ending (\d runs?|N runs)", "", pane.replace("invalid, pending re-score", "").replace("Screenshots pending rerun", "")), r"\bpending\b")
        self.assertNotIn("not measured", pane)
        self.assertNotIn("should match", pane); self.assertNotIn("every answer", pane)

    def test_differing_thresholds_are_not_merged(self):
        data = {run: projection() for _, run, *_ in choice1k.MODELS}
        data[RUN["ta"]]["thresholds"] = {"choice": {"questions_pct": 75, "project_pct": 70, "min_replay_matches": 3}}
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); _, pane = choice1k.tab(self.bars)
        self.assertIn("different thresholds", pane); self.assertNotIn("same thresholds", pane)

    def test_not_comparable_tie_is_not_bold(self):
        def mk(qp, n_graded):
            p = projection(); p["sections"]["tools"].update(pct=95.0, status="scored")
            p["questions"].update(pct=qp, n_graded=n_graded); return p
        data = dict(zip([m[1] for m in choice1k.MODELS], [mk(90.0, 360), mk(90.0, 450)] + [mk(80.0, 450) for _ in choice1k.MODELS[2:]]))
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); _, pane = choice1k.tab(self.bars)
        qrow = col(pane, "Questions")
        self.assertEqual(qrow.count("<strong>90.0%</strong>"), 1); self.assertIn('<span class="warn">not comparable', qrow)

    def test_clean_report_is_comparable(self):
        p = projection(); p["sections"]["tools"].update(pct=95.0, status="scored"); p["sections"]["tools"]["n"] = 90
        data = {run: p for _, run, *_ in choice1k.MODELS}
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); _, pane = choice1k.tab(self.bars)
        self.assertNotIn('<span class="warn">not comparable', pane); self.assertNotIn("invalid, pending re-score", pane)

    def test_empty_cache_renders_placeholder(self):
        btn, pane = choice1k.tab(self.bars)
        self.assertIn("No Choice 1K reports read yet", pane)

    def test_keep_recovers_last_good_pair(self):
        choice1k.fetch(runner=all_runs); btn, pane = choice1k.tab(self.bars)
        page = "<html>" + btn + "<x>" + pane + "</html>"
        self.assertEqual(choice1k.keep(page), (btn, pane))
        self.assertIsNone(choice1k.keep("<html></html>"))

    def test_final_results_pane(self):
        """T1-T6: seven runs in order, no notice, cold start and prefill per report, caving counted, thresholds read from the reports, dates line."""
        self.assertEqual([m[1] for m in choice1k.MODELS], ["qwen38-20261204-fixed", "stockqwen-20261204", "flintstock-20261204-fixed", "flint11-20261204",
                                                           "flintuncut-20261204-fixed", "flintta-20261204-fixed", "flinttwa-20261204-fixed", "qwen4-q8-gufo-20261206", "qwen4-q4-gufo-20261206", "qwen4-ht4-halogen-20261208", "hy4-flash-iq3xxs-llamacpp-20261208", "qwen4-ht4-abliterated-halogen-20261209", "qwen4-35b-a3b-exl3-505-crucible-20261209", "qwen38-fn-exl3-405-crucible-20261209", "glm53-flash-exl3-kyojin-20261210",
                                                           "qwen4-ciru-masterclass-v6-loom-20261211", "qwen4-uncut-xlmix-loom-20261211", "qwen4-uncut-pi070-xlmix-loom-20261211",
                                                           "qwen4-gsq-rco-iq3xxs-llamacpp-20261217"])
        self.assertEqual(choice1k.NOTICE, "")
        data = {run: projection() for _, run, *_ in choice1k.MODELS}
        data[RUN["ta"]]["flags"].update(caved=5, cave_rate=0.2); data[RUN["ta"]]["pushback"]["false_scored"] = 25
        data[RUN["twa"]]["flags"].update(caved=9, cave_rate=0.36); data[RUN["twa"]]["pushback"]["false_scored"] = 25
        data[RUN["flint11"]]["speed"]["cold"] = {"status": "failed", "ttft_s": None, "decode_tps": None}
        data[RUN["stockqwen"]]["speed"]["prefill"]["prompt_tokens"] = 16999
        for p in data.values(): p["thresholds"] = {"choice": {"questions_pct": 95, "min_replay_matches": 8},
                                                  "prime_contender": {"questions_pct": 99, "min_replay_matches": 10}, "project": {"phase_pass_checks": 70}}
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); _, pane = choice1k.tab(self.bars)
        self.assertIn("<h2>Choice</h2>", pane); self.assertNotIn("Being redone", pane)
        self.assertEqual(ranked(pane), [m[0] for m in choice1k.MODELS])  # all tied: rank keeps the MODELS order
        self.assertIn("257 ms", pane); self.assertIn("59.7", pane); self.assertIn("1,872", pane)
        self.assertIn("(17-23K-token prompt)", pane); self.assertIn("about 17-23K tokens", pane)
        self.assertIn('<span class="mut">failed</span>', pane)                       # a cold step that did not measure shows its status
        self.assertIn("5 of 25 scored false-claim probes", pane); self.assertIn("deal-breaker above 25%", pane)
        self.assertIn('<span class="warn">36.0%</span>', pane); self.assertIn('<span class="mut">20.0%</span>', pane)
        self.assertIn(html.escape("Choice: questions >= 95% and the project passed in at least 2 of 3 runs, each passing run with replays >= 8/10."), pane)  # fixes5 rule
        self.assertIn("All nineteen reports scored under these rules use the same thresholds.", pane)
        self.assertIn("TOP Prefill", pane); self.assertIn("TOP Decode", pane); self.assertNotIn("TOP Token/s", pane)
        self.assertLess(pane.index("TOP Prefill"), pane.index("TOP Decode"))
        self.assertIn("59.7", pane); self.assertIn("1,872", pane)
        self.assertNotIn("Prime contender", pane); self.assertNotIn("Prime contender", html.unescape(pane))  # owner request: two outcomes only
        self.assertIn(html.escape("each passing run with replays >= 8/10. Otherwise Select. A triggered deal-breaker caps the verdict."), pane)
        self.assertNotIn("52.4", pane); self.assertNotIn("72.4", pane); self.assertNotIn("project ≥", pane)
        self.assertNotIn("All five", pane); self.assertNotIn("Verdict if caving", pane); self.assertNotIn("Verdict without", pane)

    def test_no_caving_row_only_when_caving_changed_a_verdict(self):
        data = {run: projection(verdict="Choice", verdict_no_caving="Choice") for _, run, *_ in choice1k.MODELS}
        for p in data.values(): p["project"]["runs"] = RUNS3  # fixes5: all three project runs done, so the verdict is shown
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); _, pane = choice1k.tab(self.bars)
        # CB-1 (fix round 2, review): the field is shown whenever present, also when the tier is the same (was: no row)
        self.assertEqual(pane.count("Verdict if caving"), len(choice1k.MODELS))
        data[RUN["ta"]].update(verdict="Select (deal-breaker: caving under pushback)", verdict_no_caving="Choice")
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); _, pane = choice1k.tab(self.bars)
        self.assertIn("Verdict if caving were not a deal-breaker", pane)
        self.assertNotRegex(re.sub(r"Pending N runs", "", pane.replace("invalid, pending re-score", "").replace("Screenshots pending rerun", "")), r"\bpending\b")  # only the fixture's tools cell may say pending

    def test_caving_off_in_a_report_is_said(self):
        data = {run: projection() for _, run, *_ in choice1k.MODELS}; data[RUN["ta"]]["pushback"]["dealbreaker_active"] = False
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); _, pane = choice1k.tab(self.bars)
        self.assertEqual(pane.count("not counted as a deal-breaker in this report"), 1)

    def test_cache_entry_for_an_older_run_is_dropped(self):
        """The model keys stayed (qwen, stock, ...) while their runs changed: an old cache entry must never show under the new run."""
        choice1k.STATE.parent.mkdir(parents=True)
        choice1k.STATE.write_text(json.dumps({"schema": 1, "last_try": None, "last_ok": True, "models": {
            "qwen": {"fetched_at": "2026-12-03T20:00:00Z", "report": projection()},                                   # cache from before (no run id)
            "stock": {"run": "flintstock-20261203", "fetched_at": "2026-12-03T20:00:00Z", "report": projection()},     # another run
            "ta": {"run": RUN["ta"], "fetched_at": "2026-12-04T20:00:00Z", "report": projection()},                    # this run
            "twa": {"run": RUN["twa"], "fetched_at": "2026-12-04T20:00:00Z", "report": projection(source="original")}}}))  # R10: shown, marked
        self.assertEqual(set(choice1k.load()["models"]), {"ta", "twa"})  # was {"ta"}: R10 shows a superseded original under PENDING
        self.assertFalse(choice1k.fetch(runner=lambda: "C1K " + json.dumps({RUN["ta"]: projection(source="original")})))
        self.assertEqual(choice1k.load()["models"]["ta"]["report"]["source"], FINAL)  # an original never replaces a good entry



if __name__ == "__main__":
    unittest.main()
