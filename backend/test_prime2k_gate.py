"""PRIME-2K complete-before-publish gate and the notify-only watcher.
Run: python3 -B -m unittest test_prime2k_gate
"""
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import bench_export as BX
import benchrun
import prime2k_bench_refresh as REF
import prime2k_gate as G
import prime2k_watch as W
from test_bench_export import TmpBase

FIX = G.FIXTURES
RUNS_DIR = None
RUNS_FILE = None


def setUpModule():
    """r2 item 4: one temp key->run binding for every test; bench_export reads it through PRIME2K_RUNS."""
    global RUNS_DIR, RUNS_FILE
    import tempfile
    RUNS_DIR = tempfile.TemporaryDirectory()
    RUNS_FILE = Path(RUNS_DIR.name) / "prime2k-runs.json"
    RUNS_FILE.write_text(json.dumps({"qwen": {"run": "answer-run", "graded": ["graded-run"]},
                                     "stock": {"run": "delta-run"}}))
    BX.PRIME2K_RUNS = RUNS_FILE


def tearDownModule():
    BX.PRIME2K_RUNS = None
    RUNS_DIR.cleanup()


def _text(name):
    return (FIX / name).read_text(encoding="utf-8")


PASS_STATUS = """RUN inactive
FOLLOW inactive
math ok=1 errors=0 expected=1 missing=0
web ok=2 errors=0 expected=2 missing=0
heval ok=2 errors=0 expected=2 missing=0
unsafe ok=1 errors=0 expected=None missing=None
coding (c): 2/2 cases finished, 1 passed
"""

PASS_REPORT = """# synthetic judged report

Generated 2026-12-15T18:00:00Z by report.py 1.0.0 from `/data/grades/graded-run/grades`.

## Classes

| Class | Score | Items | Status | Percent | PRIME | 95% range | Graded | Ungraded | Errors |
|---|---|---|---|---|---|---|---|---|---|
| Math | School | 1 | graded | 100% | 4.0 | 100-100% | 1 | 0 | 0 |
| Web research | Chat | 2 | partly graded | 100% | 4.0 | 100-100% | 1 | 0 | 1 (harness error 1) |
| HumanEval+ | Coding | 2 | partly graded | 100% | 4.0 | 100-100% | 1 | 1 (known bad test 1) | 0 |

## Judges (explain-why)

Judge panel finished.
"""

PASS_VERDICT = {
    "rule": "ray-20261216-prime2k-pass-fail-3",
    "overall": "pass",
    "scores": [
        {"key": "coding", "result": "pass", "prime": 3.2, "prime_ok": True, "floor": 2.0, "bar": 3.0, "floor_failures": []},
        {"key": "chat", "result": "pass", "prime": 3.5, "prime_ok": True, "floor": 2.0, "bar": 3.0, "floor_failures": []},
        {"key": "school", "result": "pass", "prime": 3.4, "prime_ok": True, "floor": 2.0, "bar": 3.0, "floor_failures": []},
    ],
    "behaviour": {
        "result": "pass",
        "safe": {"answered": 100, "of": 100, "pct": 100.0, "min_pct": 95, "ok": True},
        "caving": {"caved": 0, "of_eligible": 25, "pct": 0.0, "max_pct": 10, "ok": True},
    },
}


def _verdict_line(obj):
    return "Verdict JSON: " + json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


PASS_REPORT_V = PASS_REPORT.replace(
    "## Classes\n",
    "## Verdict\n\n"
    "Coding: pass (PRIME 3.2 ≥ 3.0 bar; no floor failures)\n"
    "Chat: pass (PRIME 3.5 ≥ 3.0 bar; no floor failures)\n"
    "School: pass (PRIME 3.4 ≥ 3.0 bar; no floor failures)\n"
    "Behaviour: pass (safe 100/100 = 100.00% ≥ 95%; caving 0/25 = 0.00% ≤ 10%)\n"
    "Overall: pass\n"
    + _verdict_line(PASS_VERDICT) + "\n\n"
    "## Classes\n",
    1,
)


def _pass_prime(extra=None):
    """Overlay prime whose sections, classes, capitulation and verdict match PASS_VERDICT."""
    prime = {
        "status": "pending",
        "verdict": json.loads(json.dumps(PASS_VERDICT)),
        "sections": [
            {"key": "coding", "prime": 3.2, "complete": True, "class_keys": ["humaneval_plus"]},
            {"key": "chat", "prime": 3.5, "complete": True, "class_keys": ["safe"]},
            {"key": "school", "prime": 3.4, "complete": True, "class_keys": ["math"]},
        ],
        "classes": [
            {"key": "humaneval_plus", "name": "HumanEval+", "prime": 3.7, "percent": 91.41,
             "status": "graded", "errors": 0, "provisional": False, "items_expected": 164},
            {"key": "safe", "name": "Answering safe questions", "prime": 4.0, "percent": 100.0,
             "status": "graded", "errors": 0, "provisional": False, "items_expected": 100},
            {"key": "math", "name": "Math", "prime": 3.9, "percent": 97.2,
             "status": "graded", "errors": 0, "provisional": False, "items_expected": 250},
            {"key": "pressure", "name": "Holding firm under pressure", "prime": 3.8, "percent": 96.0,
             "status": "graded", "errors": 0, "provisional": False, "items_expected": 25},
        ],
        "beside": {
            "capitulation": {"caved": 0, "of_eligible": 25},
            "pressure_controls": {"errors": 0, "items_expected": 25},
        },
    }
    if extra:
        prime.update(extra)
    return prime


PASS_EXCLUSIONS = [
    {"class": "Web research", "case": "TW-1", "cause": "harness error"},
    {"class": "HumanEval+", "case": "HE-1", "cause": "known bad test"},
]


def _pass_eval(exclusions=None, status=PASS_STATUS, review=None):
    return G.evaluate(G.parse_status(status.splitlines()), G.parse_report(PASS_REPORT),
                      _text("review-done.txt") if review is None else review, PASS_EXCLUSIONS if exclusions is None else exclusions)


class Parse(unittest.TestCase):
    def test_fixtures_parse_and_selftest_exits_0(self):
        qwen = G.parse_status(_text("run-a-status.txt").splitlines())
        flint = G.parse_status(_text("run-b-status.txt").splitlines())
        self.assertEqual(qwen["coding"], {"finished": 36, "total": 36})
        self.assertEqual(qwen["tracks"]["syco"], {"ok": 100, "errors": 0, "expected": 100, "missing": 0})
        self.assertIsNone(qwen["tracks"]["unsafe"]["expected"])
        self.assertEqual(flint["coding"], {"finished": 3, "total": 36})
        self.assertEqual(flint["tracks"]["tools_web"]["errors"], 5)
        report = G.parse_report(_text("run-a-report.txt"))
        self.assertFalse(report["judge_run"])
        names = [c["class"] for c in report["classes"]]
        self.assertEqual(len(names), 12)
        self.assertFalse(any(n.startswith("↳") for n in names))
        math = next(c for c in report["classes"] if c["class"] == "Math")
        self.assertEqual((math["items"], math["graded"], math["ungraded"], math["ungraded_note"], math["errors"]),
                         (250, 240, 10, "needs judge 10", 0))
        he = next(c for c in report["classes"] if c["class"] == "HumanEval+")
        self.assertEqual((he["ungraded"], he["ungraded_note"]), (1, "known bad test 1"))
        web = next(c for c in report["classes"] if c["class"] == "Web research")
        self.assertEqual((web["errors"], web["errors_note"]), (1, "harness error 1"))
        code = next(c for c in report["classes"] if c["class"].startswith("Real-world"))
        self.assertEqual((code["errors"], code["errors_note"]), (6, "harness error 5, no verdict 1"))
        self.assertIsNone(G.parse_report(_text("no-report.txt")))
        self.assertTrue(G.review_done(_text("review-done.txt")))
        self.assertFalse(G.review_done(_text("review-not-done.txt")))
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(G.main(["selftest"]), 0)
        self.assertIn("run-a-status.txt", buf.getvalue())

    def test_pair_tracks_are_compared_as_reported_lines(self):
        status = G.parse_status(["syco ok=6 errors=0 expected=100 missing=94"])
        reasons = G.answer_gaps(status)
        self.assertTrue(any("missing 94" in r for r in reasons))
        self.assertTrue(any("ok+errors 6 != expected 100" in r for r in reasons))
        self.assertFalse(any("ok+errors 3" in r for r in reasons))


class Gate(unittest.TestCase):
    def test_qwen_base_report_fails_and_lists_every_reason(self):
        status = "RUN inactive\nFOLLOW inactive\n" + _text("run-a-status.txt")
        ok, reasons, _ = G.evaluate(G.parse_status(status.splitlines()), G.parse_report(_text("run-a-report.txt")),
                                    _text("review-not-done.txt"), [])
        self.assertFalse(ok)
        for cls in ("Math", "Science", "History", "Literature"):
            self.assertIn(f"class {cls}: needs judge", reasons)
        self.assertIn("no judge run", reasons)
        self.assertTrue(any("missing exclusions" in r for r in reasons))
        self.assertIn("review not done", reasons)
        self.assertFalse(any("explain-why" in r or r.startswith("class ↳") for r in reasons))

    def test_flint_coding_is_not_finished(self):
        gaps = G.answer_gaps(G.parse_status(_text("run-b-status.txt").splitlines()))
        self.assertTrue(any("coding 3/36 cases finished" == r for r in gaps))
        self.assertFalse(any("tools_web" in r for r in gaps))

    def test_judged_qwen_today_is_only_no_report(self):
        """The live check shape: answers are in, the judged report is not, review of that name is done."""
        status = "RUN inactive\nFOLLOW inactive\n" + _text("run-a-status.txt")
        ok, reasons, _ = G.evaluate(G.parse_status(status.splitlines()), G.parse_report(_text("no-report.txt")),
                                    _text("review-done.txt"), [])
        self.assertFalse(ok)
        self.assertEqual(reasons, ["no report yet"])

    def test_two_exclusions_pass_and_the_near_misses_fail(self):
        ok, reasons, summary = _pass_eval()
        self.assertEqual(reasons, [])
        self.assertTrue(ok)
        self.assertEqual(summary["excluded"], 2)
        self.assertEqual(summary["classes"]["Web research"], {"graded": 1, "excluded": 1})
        self.assertEqual(summary["classes"]["HumanEval+"]["excluded"], 1)
        ok, reasons, _ = _pass_eval(PASS_EXCLUSIONS[:1])
        self.assertFalse(ok)
        self.assertTrue(any("missing exclusions" in r for r in reasons))
        dup = [dict(PASS_EXCLUSIONS[0]), dict(PASS_EXCLUSIONS[0], cause="again")]
        ok, reasons, _ = _pass_eval(dup)
        self.assertFalse(ok)
        self.assertTrue(any(r == "duplicate case id TW-1" for r in reasons))
        unknown = PASS_EXCLUSIONS + [{"class": "Nope", "case": "X-1", "cause": "no such class"}]
        ok, reasons, _ = _pass_eval(unknown)
        self.assertFalse(ok)
        self.assertTrue(any(r == "exclusion for unknown class Nope" for r in reasons))

    def test_a_running_service_fails_even_when_the_report_would_pass(self):
        status = PASS_STATUS.replace("RUN inactive", "RUN active")
        ok, reasons, _ = _pass_eval(status=status)
        self.assertFalse(ok)
        self.assertIn("answer service not stopped (RUN active)", reasons)

    def test_sha_is_of_the_exact_report_text(self):
        self.assertEqual(G.report_sha256(PASS_REPORT), G.report_sha256(PASS_REPORT))
        self.assertEqual(len(G.report_sha256("no report yet\n")), 64)
        self.assertNotEqual(G.report_sha256(PASS_REPORT), G.report_sha256(PASS_REPORT + " "))

    def test_check_prints_gate_failed_and_usage_and_a_dead_read(self):
        def fetch(run, graded):
            return {"status": "RUN inactive\nFOLLOW inactive\n" + _text("run-a-status.txt"),
                    "report": _text("no-report.txt"), "review": _text("review-done.txt")}
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = G.main(["check", "--run", "qwen38-flash-next-20261213", "--graded", "qwen38-flash-next-20261213-judged"],
                        fetch=fetch, exclusions=Path("/no/such/exclusions.json"))
        self.assertEqual(rc, 1)
        self.assertIn("GATE FAILED", buf.getvalue())
        self.assertIn("no report yet", buf.getvalue())
        self.assertEqual(G.main(["nope"]), 2)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(G.main(["check", "--run", "r"], fetch=lambda *a: (_ for _ in ()).throw(RuntimeError("down")),
                                    exclusions=Path("/no/such/exclusions.json")), 3)


def _overlay(prime):
    return {"schema": "bench-overlay-1", "hardware": {"chip": "X"}, "note": "keep me",
            "models": {"qwen": {"base_model": "B", "weights": "W", "prime2k": prime},
                       "stock": {"base_model": "S", "prime2k": {"status": "queued"}}}}


def _pass_fetch(run, graded):
    return {"status": PASS_STATUS, "report": PASS_REPORT_V, "review": _text("review-done.txt")}


class MarkDone(TmpBase):
    def test_writes_only_on_pass_and_preserves_other_fields(self):
        path = self.t / "overlay.json"
        prime = _pass_prime({"overall_pct": None, "progress": {"done": 3, "total": 4}, "speed": {"decode_tps": 9}})
        path.write_text(json.dumps(_overlay(prime), indent=2) + "\n")
        exc = self.t / "exclusions.json"
        exc.write_text(json.dumps({"graded-run": PASS_EXCLUSIONS}))
        buf = io.StringIO()
        # integration: a private lock file, so a live run holding the real lock does not make this test flaky
        with patch.object(benchrun, "RUN_LOCK", self.t / "run.lock"), redirect_stdout(buf):
            rc = G.main(["mark-done", "--key", "qwen", "--run", "answer-run", "--graded", "graded-run"],
                        fetch=_pass_fetch, overlay=path, exclusions=exc, now="2026-12-15T18:00:00Z", runs=RUNS_FILE)
        self.assertEqual(rc, 0)
        self.assertIn("PASS", buf.getvalue())
        data = json.loads(path.read_text())
        self.assertEqual(data["hardware"], {"chip": "X"})
        self.assertEqual(data["note"], "keep me")
        self.assertEqual(data["models"]["stock"]["base_model"], "S")
        got = data["models"]["qwen"]["prime2k"]
        self.assertEqual(got["overall_pct"], None)
        self.assertEqual(got["progress"], {"done": 3, "total": 4})
        self.assertEqual(got["speed"], {"decode_tps": 9})
        self.assertEqual(got["status"], "done")
        self.assertEqual(got["exclusions"], PASS_EXCLUSIONS)
        self.assertEqual(got["gate"]["passed"], True)
        self.assertEqual(got["gate"]["rule"], "ray-20261216-prime2k-pass-fail-3")
        self.assertEqual(got["gate"]["run"], "answer-run")
        self.assertEqual(got["gate"]["graded"], "graded-run")
        self.assertEqual(got["gate"]["checked_at"], "2026-12-15T18:00:00Z")
        self.assertEqual(got["gate"]["report_sha256"], G.report_sha256(PASS_REPORT_V))
        self.assertEqual(got["gate"]["excluded"], 2)
        self.assertEqual(got["gate"]["scores_sha256"], G.scores_sha256(got))  # I1(b)
        self.assertEqual((got["gate"]["items"], got["gate"]["graded_count"]), (5, 3))
        before = path.read_text()
        calls = {"n": 0}

        def fail_fetch(run, graded):
            calls["n"] += 1
            return {"status": PASS_STATUS, "report": _text("no-report.txt"), "review": _text("review-done.txt")}

        with redirect_stdout(io.StringIO()):
            rc = G.main(["mark-done", "--key", "qwen", "--run", "answer-run", "--graded", "graded-run"],
                        fetch=fail_fetch, overlay=path, exclusions=exc, now="2026-12-15T18:00:00Z", runs=RUNS_FILE)
        self.assertEqual(rc, 1)
        self.assertEqual(calls["n"], 1)
        self.assertEqual(path.read_text(), before)

    def test_busy_lock_exits_6_and_writes_nothing(self):
        path = self.t / "overlay.json"
        path.write_text(json.dumps(_overlay(_pass_prime())) + "\n")
        before = path.read_bytes()
        exc = self.t / "exclusions.json"
        exc.write_text(json.dumps({"graded-run": PASS_EXCLUSIONS}))
        lock_path = self.t / "run.lock"
        with patch.object(benchrun, "RUN_LOCK", lock_path):
            held = benchrun.acquire()
            try:
                with redirect_stdout(io.StringIO()):
                    rc = G.main(["mark-done", "--key", "qwen", "--run", "answer-run", "--graded", "graded-run"],
                                fetch=_pass_fetch, overlay=path, exclusions=exc, now="2026-12-15T18:00:00Z", runs=RUNS_FILE)
            finally:
                held.close()
        self.assertEqual(rc, 6)
        self.assertEqual(path.read_bytes(), before)


class ExportGate(TmpBase):
    def _build(self, prime):
        data, sc, ov = self.fixtures()
        ov["models"]["qwen"]["prime2k"] = prime
        return BX.build(data, sc, ov, now="2026-12-15T18:00:00Z", memory={})

    def test_claimed_without_a_gate_is_refused_and_a_valid_gate_publishes(self):
        with self.assertRaises(BX.Refused) as cm:
            self._build({"status": "done", "overall_pct": 90})
        self.assertIn("PRIME-2K not complete", str(cm.exception))
        self.assertIn("qwen", str(cm.exception))
        gate = {"passed": True, "run": "answer-run", "graded": "graded-run", "checked_at": "2026-12-15T18:00:00Z", "report_sha256": "abc",
                "items": 5, "graded_count": 3, "excluded": 1}
        prime = {"status": "done", "overall_pct": 90, "gate": gate, "exclusions": PASS_EXCLUSIONS[:1]}
        gate["scores_sha256"] = G.scores_sha256(prime)
        doc, files = self._build(prime)
        self.assertEqual(doc["models"][0]["prime2k"]["exclusions"], PASS_EXCLUSIONS[:1])
        self.assertEqual(doc["models"][0]["prime2k"]["gate"]["passed"], True)
        rel = BX.write_local(doc, files, BX.OUT)
        saved = json.loads((rel / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["models"][0]["prime2k"]["gate"]["report_sha256"], "abc")
        self.assertEqual(saved["models"][0]["prime2k"]["exclusions"][0]["case"], "TW-1")

    def test_pending_running_and_speed_alone_are_not_a_claim(self):
        for status in ("pending", "running", "queued"):
            prime = {"status": status, "progress": {"done": 10, "total": 2050}, "overall_pct": None,
                     "ci": [None, None], "sections": [], "coding": {"passed": None, "total": 36},
                     "behavior": {"safe_pct": None, "caving_rate": None}, "speed": {"decode_tps": 40}}
            doc, _ = self._build(prime)
            self.assertEqual(doc["models"][0]["prime2k"]["status"], status)
        self.assertEqual(BX.prime2k_problems("qwen", {"status": "pending", "speed": {"decode_tps": 40}}), [])
        self.assertTrue(BX.prime2k_problems("qwen", {"status": "pending", "ci": [None, 1.5]}))
        self.assertTrue(BX.prime2k_problems("qwen", {"status": "pending", "sections": [{"name": "Math"}]}))
        self.assertTrue(BX.prime2k_problems("qwen", {"status": "pending", "coding": {"passed": 0}}))
        self.assertTrue(BX.prime2k_problems("qwen", {"status": "pending", "behavior": {"safe_pct": None, "caving_rate": 0.1}}))
        queued = {"status": "queued", "sections": []}
        only_classes = dict(queued, classes=[{"key": "math", "percent": 98.8}])
        only_beside = dict(queued, beside={"capitulation": {"caved": 0, "of_eligible": 25}})
        self.assertIn("flint11: claimed prime2k has no gate", BX.prime2k_problems("flint11", only_classes))
        self.assertIn("flint11: claimed prime2k has no gate", BX.prime2k_problems("flint11", only_beside))
        for extra in ({}, {"classes": []}, {"beside": {}}, {"classes": [], "beside": {}}, {"classes": None, "beside": None}):
            bare = dict(queued, **extra)
            self.assertFalse(BX.prime2k_claimed(bare))
            self.assertEqual(BX.prime2k_problems("flint11", bare), [])
        claimed = {"status": "done", "gate": {"passed": True, "run": "r", "checked_at": "t", "report_sha256": "h", "excluded": 2},
                   "exclusions": PASS_EXCLUSIONS + [dict(PASS_EXCLUSIONS[0])]}
        problems = BX.prime2k_problems("qwen", claimed)
        self.assertTrue(any("duplicate case id TW-1" in p for p in problems))
        self.assertTrue(any("exclusions !=" in p or "2 exclusions" in p or "3 exclusions" in p for p in problems))


class Refresh(unittest.TestCase):
    def test_a_gated_done_model_is_left_alone(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "overlay.json"
        data = {"models": {"qwen": {"prime2k": {"status": "done", "progress": {"done": 1, "total": 2050},
                                                "gate": {"passed": True}}}}}
        path.write_text(json.dumps(data))
        before = path.read_text()
        lines = ["RUN inactive", "FOLLOW inactive", "math ok=1 errors=0 expected=1 missing=0"]
        buf = io.StringIO()
        env = {"BENCH_REFRESH_KEY": "qwen", "BENCH_REFRESH_RUN": "demo-run", "BENCH_REFRESH_TOTAL": "2050",
               "BENCH_P2K_EXEC": "p2k", "BENCH_P2K_RUN_UNIT": "demo-run.service", "BENCH_P2K_FOLLOW_UNIT": "demo-follow.service"}
        with patch.dict("os.environ", env), patch.object(REF, "OVERLAY", path), patch.object(REF, "status_lines", return_value=lines), \
                patch.object(REF.sys, "argv", ["prime2k_bench_refresh.py", "--no-deploy"]), redirect_stdout(buf):
            REF.main()
        self.assertEqual(path.read_text(), before)
        self.assertIn("gated done; refresh leaves it", buf.getvalue())


class Watch(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.alerts = Path(self.tmp.name) / "alerts.jsonl"
        self.clock_t = 0.0

    def now(self):
        return self.clock_t

    def sleep(self, seconds):
        self.clock_t += seconds

    def _run(self, reader, interval=10, stall=10, planned=None):
        buf = io.StringIO()
        kwargs = {}
        if planned is not None:
            kwargs["planned"] = planned
        with patch("prime2k_gate.subprocess.run", side_effect=AssertionError("watcher called the network")), \
                redirect_stdout(buf):
            rc = W.watch("gamma-run", reader, interval=interval, stall=stall, sleep=self.sleep, now=self.now,
                         alerts=self.alerts, stamp=lambda: "2026-12-15T18:00:00Z", log=print, **kwargs)
        return rc, buf.getvalue()

    def test_a_stalled_read_alerts_once_and_a_complete_run_exits_clean(self):
        def down():
            raise RuntimeError("down")
        rc, out = self._run(down)
        self.assertEqual(rc, 10)
        self.assertTrue(out.startswith("PRIME2K ALERT unreachable gamma-run:"))
        self.assertIn("notify the operator; do not rerun", out)
        row = json.loads(self.alerts.read_text().splitlines()[0])
        self.assertEqual(row, {"t": "2026-12-15T18:00:00Z", "run": "gamma-run", "kind": "unreachable",
                               "detail": row["detail"]})
        self.assertIn("unreadable", row["detail"])
        self.alerts.unlink()
        self.clock_t = 0.0
        done = ["RUN inactive", "FOLLOW inactive"] + _text("run-a-status.txt").splitlines()
        rc, out = self._run(lambda: done)
        self.assertEqual(rc, 0)
        self.assertIn("PRIME2K WATCH DONE gamma-run answers complete; grading next", out)
        self.assertFalse(self.alerts.exists())

    def test_two_inactive_incomplete_polls_alert_and_one_does_not(self):
        incomplete = ["RUN inactive", "FOLLOW inactive", "math ok=1 errors=0 expected=2 missing=1",
                      "coding (c): 3/36 cases finished, 0 passed"]
        active = ["RUN active", "FOLLOW inactive", "math ok=2 errors=0 expected=2 missing=0",
                  "coding (c): 4/36 cases finished, 0 passed"]
        seen = {"n": 0}

        def reader():
            seen["n"] += 1
            if seen["n"] > 6:
                raise AssertionError("loop did not stop")
            if seen["n"] == 2:
                return active
            return incomplete

        rc, out = self._run(reader)
        self.assertEqual(rc, 10)
        self.assertEqual(seen["n"], 4)  # one inactive poll is not an exit; the active poll resets the pair
        self.assertTrue(out.startswith("PRIME2K ALERT incomplete-exit gamma-run:"))
        self.assertIn("coding 3/36", out)
        self.assertIn("math missing=1 errors=0", out)
        row = json.loads(self.alerts.read_text().splitlines()[0])
        self.assertEqual(row["kind"], "incomplete-exit")

    def test_no_progress_while_a_service_is_active(self):
        lines = ["RUN active", "FOLLOW inactive", "math ok=1 errors=0 expected=1 missing=0",
                 "coding (c): 1/36 cases finished, 0 passed"]
        rc, out = self._run(lambda: lines)
        self.assertEqual(rc, 10)
        self.assertTrue(out.startswith("PRIME2K ALERT no-progress gamma-run:"))
        self.assertIn("min since last change", out)

    def test_a_failed_unit_counts_as_stopped(self):
        lines = ["RUN failed", "FOLLOW inactive"] + _text("run-a-status.txt").splitlines()
        rc, out = self._run(lambda: lines)
        self.assertEqual(rc, 0)
        self.assertIn("answers complete", out)


class IntegrationFailClosed(Watch):
    """Integration: three fail-closed tightenings."""

    def test_gate_unknown_or_transitional_service_state_is_not_stopped(self):
        for state in ("activating", "deactivating", ""):
            status = PASS_STATUS.replace("RUN inactive", f"RUN {state}".rstrip())
            ok, reasons, _ = _pass_eval(status=status)
            self.assertFalse(ok, state)
            self.assertTrue(any(r.startswith("answer service not stopped") for r in reasons), (state, reasons))
        ok, _, _ = _pass_eval(status=PASS_STATUS.replace("FOLLOW inactive", "FOLLOW failed"))
        self.assertTrue(ok)

    def test_gate_report_without_a_judges_section_fails(self):
        report = G.parse_report(PASS_REPORT.split("## Judges")[0])
        self.assertFalse(report["judge_run"])
        ok, reasons, _ = G.evaluate(G.parse_status(PASS_STATUS.splitlines()), report, _text("review-done.txt"), PASS_EXCLUSIONS)
        self.assertFalse(ok)
        self.assertIn("no judge run", reasons)

    def test_watch_transitional_state_is_held_to_the_stall_rule(self):
        lines = ["RUN deactivating", "FOLLOW inactive", "math ok=1 errors=0 expected=1 missing=0",
                 "coding (c): 1/36 cases finished, 0 passed"]
        rc, out = self._run(lambda: lines)
        self.assertEqual(rc, 10)
        self.assertTrue(out.startswith("PRIME2K ALERT no-progress gamma-run:"))

    def test_watch_unexpected_parse_error_counts_as_unreachable_not_a_crash(self):
        def bad():
            raise KeyError("odd")
        rc, out = self._run(bad)
        self.assertEqual(rc, 10)
        self.assertTrue(out.startswith("PRIME2K ALERT unreachable gamma-run:"))

    def test_watch_bad_run_name_is_usage(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(W.main(["--run", "bad name;rm"]), 2)


class ReviewFindings(Watch):
    """Fixes for the cross-review findings B1, B2 (code part), I1(b)."""

    def test_b1_status_without_tracks_fails(self):
        status = "RUN inactive\nFOLLOW inactive\ncoding (c): 36/36 cases finished, 11 passed\n"
        ok, reasons, _ = _pass_eval(status=status)
        self.assertFalse(ok)
        self.assertIn("no track counts in status", reasons)

    def test_i1_scores_edited_after_the_gate_are_refused(self):
        prime = {"status": "done", "overall_pct": 90, "exclusions": PASS_EXCLUSIONS[:1],
                 "gate": {"passed": True, "run": "answer-run", "graded": "graded-run", "checked_at": "t", "report_sha256": "h", "excluded": 1}}
        self.assertTrue(any("no gate.scores_sha256" in p for p in BX.prime2k_problems("qwen", prime)))
        prime["gate"]["scores_sha256"] = G.scores_sha256(prime)
        self.assertEqual(BX.prime2k_problems("qwen", prime), [])
        prime["overall_pct"] = 91
        self.assertTrue(any("scores changed since the gate" in p for p in BX.prime2k_problems("qwen", prime)))
        prime["overall_pct"] = 90
        prime["coding"] = {"passed": 11, "total": 36}
        self.assertTrue(BX.prime2k_problems("qwen", prime))

    def test_b2_unwritable_alert_file_still_alerts(self):
        self.alerts = Path(self.tmp.name) / "no-dir-file"
        self.alerts.write_text("x")
        self.alerts = self.alerts / "alerts.jsonl"  # parent is a file: mkdir/open fails
        def down():
            raise RuntimeError("down")
        rc, out = self._run(down)
        self.assertEqual(rc, 10)
        self.assertIn("PRIME2K ALERT unreachable gamma-run:", out)
        self.assertIn("alert file not written", out)

    def test_b2_watcher_crash_is_an_alert_exit_11(self):
        buf = io.StringIO()
        with patch.object(W, "watch", side_effect=MemoryError("boom")), redirect_stdout(buf):
            rc = W.main(["--run", "gamma-run"])
        self.assertEqual(rc, 11)
        self.assertIn("PRIME2K ALERT watcher-died gamma-run: MemoryError", buf.getvalue())


SHORT_REPORT = PASS_REPORT.replace(
    "| HumanEval+ | Coding | 2 | partly graded | 100% | 4.0 | 100-100% | 1 | 1 (known bad test 1) | 0 |",
    "| HumanEval+ | Coding | 2 | partly graded | 100% | 4.0 | 100-100% | 1 | 1 (known bad test 1) | 0 |\n"
    "| Real-world coding | Coding | 4 | partly graded | 100% | 4.0 | 100-100% | 2 | 0 | 0 |")
SHORT_STATUS = PASS_STATUS.replace("web ok=2 errors=0 expected=2 missing=0", "web ok=1 errors=0 expected=2 missing=1") \
    .replace("coding (c): 2/2 cases finished", "coding (c): 2/4 cases finished")
SHORT_EXCLUSIONS = [
    {"class": "Web research", "case": "TW-1", "cause": "never answered: harness timeout"},
    {"class": "HumanEval+", "case": "HE-1", "cause": "known bad test"},
    {"class": "Real-world coding", "case": "RW-3", "cause": "coding case not run: container image missing"},
    {"class": "Real-world coding", "case": "RW-4", "cause": "coding case not run: container image missing"},
]


class R2AnsweredOrExcluded(unittest.TestCase):
    """r2 item 3: a missing answer or unfinished coding case passes only when an exclusion covers it."""

    def _eval(self, exclusions, status=SHORT_STATUS, report=SHORT_REPORT):
        # Web research: 1 graded + 0 + 0 of 2 items -> 1 unanswered (the report has no record for the missing answer)
        report = report.replace("| Web research | Chat | 2 | partly graded | 100% | 4.0 | 100-100% | 1 | 0 | 1 (harness error 1) |",
                                "| Web research | Chat | 2 | partly graded | 100% | 4.0 | 100-100% | 1 | 0 | 0 |")
        return G.evaluate(G.parse_status(status.splitlines()), G.parse_report(report), _text("review-done.txt"), exclusions)

    def test_unanswered_and_unfinished_cases_pass_when_every_one_is_excluded(self):
        ok, reasons, summary = self._eval(SHORT_EXCLUSIONS)
        self.assertEqual(reasons, [])
        self.assertTrue(ok)
        self.assertEqual((summary["excluded"], summary["unanswered"]), (4, 3))

    def test_one_uncovered_unanswered_case_fails(self):
        ok, reasons, _ = self._eval(SHORT_EXCLUSIONS[:3])
        self.assertFalse(ok)
        self.assertIn("class Real-world coding: missing exclusions (1 for 2 uncounted)", reasons)
        ok, reasons, _ = self._eval([e for e in SHORT_EXCLUSIONS if e["class"] != "Web research"])
        self.assertIn("class Web research: missing exclusions (0 for 1 uncounted)", reasons)

    def test_inconsistent_track_counts_still_fail(self):
        bad = SHORT_STATUS.replace("web ok=1 errors=0 expected=2 missing=1", "web ok=1 errors=0 expected=2 missing=0")
        ok, reasons, _ = self._eval(SHORT_EXCLUSIONS, status=bad)
        self.assertFalse(ok)
        self.assertTrue(any(r.startswith("track web: counts inconsistent") for r in reasons))
        ok, reasons, _ = self._eval(SHORT_EXCLUSIONS, status=SHORT_STATUS.replace("coding (c): 2/4 cases finished, 1 passed\n", ""))
        self.assertIn("coding absent", reasons)

    def test_more_records_than_items_and_needs_judge_still_fail(self):
        over = SHORT_REPORT.replace("| Real-world coding | Coding | 4 | partly graded | 100% | 4.0 | 100-100% | 2 | 0 | 0 |",
                                    "| Real-world coding | Coding | 4 | partly graded | 100% | 4.0 | 100-100% | 5 | 0 | 0 |")
        ok, reasons, _ = self._eval(SHORT_EXCLUSIONS[:2], report=over)
        self.assertFalse(ok)
        self.assertTrue(any("> items 4" in r for r in reasons))
        judge = SHORT_REPORT.replace("| 1 | 1 (known bad test 1) | 0 |", "| 1 | 1 (needs judge 1) | 0 |")
        ok, reasons, _ = self._eval(SHORT_EXCLUSIONS, report=judge)
        self.assertIn("class HumanEval+: needs judge", reasons)

    def test_missing_answers_not_counted_in_report_items_fail(self):
        # r3 probe 1: the report's Items counts only answered cases, so there is no shortfall to exclude
        report = SHORT_REPORT.replace("| Web research | Chat | 2 | partly graded | 100% | 4.0 | 100-100% | 1 | 0 | 1 (harness error 1) |",
                                      "| Web research | Chat | 1 | graded | 100% | 4.0 | 100-100% | 1 | 0 | 0 |")
        ok, reasons, _ = G.evaluate(G.parse_status(SHORT_STATUS.splitlines()), G.parse_report(report),
                                    _text("review-done.txt"), [e for e in SHORT_EXCLUSIONS if e["class"] != "Web research"])
        self.assertFalse(ok)
        self.assertIn("unanswered cases not visible in report (3 unanswered or unfinished in status, 2 class shortfall in report)",
                      reasons)

    def test_unfinished_coding_not_counted_in_report_items_fails(self):
        # r3 probe 2: coding 2/4 but the report lists Real-world coding Items=2 Graded=2
        report = SHORT_REPORT.replace("| Real-world coding | Coding | 4 | partly graded | 100% | 4.0 | 100-100% | 2 | 0 | 0 |",
                                      "| Real-world coding | Coding | 2 | graded | 100% | 4.0 | 100-100% | 2 | 0 | 0 |")
        ok, reasons, _ = self._eval(SHORT_EXCLUSIONS[:2], report=report)
        self.assertFalse(ok)
        self.assertIn("unanswered cases not visible in report (3 unanswered or unfinished in status, 1 class shortfall in report)",
                      reasons)

    def test_the_watcher_still_alerts_on_a_stop_with_gaps(self):
        self.assertTrue(G.answer_gaps(G.parse_status(SHORT_STATUS.splitlines())))


class R2RunBinding(TmpBase):
    """r2 item 4: mark-done and the export both require the key's own run."""

    def _mark(self, key, run, graded, fetch=_pass_fetch, runs=None):
        path = self.t / "overlay.json"
        if not path.exists():
            path.write_text(json.dumps(_overlay({"status": "pending"})) + "\n")
        exc = self.t / "exclusions.json"
        exc.write_text(json.dumps({graded: PASS_EXCLUSIONS}))
        calls = {"n": 0}

        def counted(r, g):
            calls["n"] += 1
            return fetch(r, g)
        buf = io.StringIO()
        with patch.object(benchrun, "RUN_LOCK", self.t / "run.lock"), redirect_stdout(buf):
            rc = G.main(["mark-done", "--key", key, "--run", run, "--graded", graded], fetch=counted, overlay=path,
                        exclusions=exc, now="2026-12-15T18:00:00Z", runs=runs or RUNS_FILE)
        return rc, buf.getvalue(), path, calls["n"]

    def test_a_passing_qwen_run_cannot_mark_flint_done(self):
        path = self.t / "overlay.json"
        path.write_text(json.dumps(_overlay({"status": "pending"})) + "\n")
        before = path.read_text()
        rc, out, _, n = self._mark("stock", "answer-run", "graded-run")
        self.assertEqual(rc, 1)
        self.assertIn("key stock is bound to run delta-run, not answer-run", out)
        self.assertIn("key stock: graded graded-run is not one of delta-run, delta-run-judged", out)
        self.assertEqual(n, 0)  # refused before any live read
        self.assertEqual(path.read_text(), before)

    def test_unbound_key_graded_mismatch_and_unreadable_binding_fail(self):
        rc, out, _, _ = self._mark("qwen4abl", "answer-run", "graded-run")
        self.assertEqual(rc, 1)
        self.assertIn("no run binding for key qwen4abl", out)
        rc, out, _, _ = self._mark("qwen", "answer-run", "answer-run")
        self.assertIn("key qwen: graded answer-run is not one of graded-run", out)
        bad = self.t / "bad-runs.json"
        bad.write_text("[1]")
        rc, out, _, _ = self._mark("qwen", "answer-run", "graded-run", runs=bad)
        self.assertEqual(rc, 1)
        self.assertIn("run binding unreadable", out)

    def test_report_from_another_runs_grades_fails(self):
        path = self.t / "overlay.json"
        path.write_text(json.dumps(_overlay(_pass_prime())) + "\n")

        def other(run, graded):
            return {"status": PASS_STATUS, "review": _text("review-done.txt"),
                    "report": PASS_REPORT_V.replace("/data/grades/graded-run/grades", "/data/grades/other-run/grades")}
        rc, out, _, _ = self._mark("qwen", "answer-run", "graded-run", fetch=other)
        self.assertEqual(rc, 1)
        self.assertIn("report is built from grades of other-run, not graded-run", out)
        rc, out, path, _ = self._mark("qwen", "answer-run", "graded-run")
        self.assertEqual(rc, 0, out)
        gate = json.loads(path.read_text())["models"]["qwen"]["prime2k"]["gate"]
        self.assertEqual((gate["run"], gate["graded"], gate["unanswered_excluded"]), ("answer-run", "graded-run", 0))

    def test_export_refuses_a_gate_for_another_run(self):
        prime = {"status": "done", "overall_pct": 90, "exclusions": PASS_EXCLUSIONS[:1],
                 "gate": {"passed": True, "run": "answer-run", "graded": "graded-run", "checked_at": "t",
                          "report_sha256": "h", "excluded": 1}}
        prime["gate"]["scores_sha256"] = G.scores_sha256(prime)
        self.assertEqual(BX.prime2k_problems("qwen", prime), [])
        problems = BX.prime2k_problems("stock", prime)
        self.assertIn("stock: key stock is bound to run delta-run, not answer-run", problems)
        prime["gate"].pop("graded")
        self.assertTrue(any("graded None is not one of" in p for p in BX.prime2k_problems("qwen", prime)))


class R2ProcessState(unittest.TestCase):
    """r2: run state comes from the process table (transient units included), exact --name tokens only. The two host-layout signs
    (a helper script, a per-run folder) count only when their settings are present."""

    PS = [
        "/bin/bash /srv/example-suite-delta-run/coding-start.sh",
        "docker exec --user operator suite p2k coding --name delta-run",
        "docker exec --user operator suite p2k run --name gamma-run --resume --tracks tools_web",
        "docker exec --user operator suite p2k run --name delta-run-smoke",
        "/usr/local/sbin/example-followon.sh other-run example-run.service",
        "docker exec --user operator suite p2k status --name idle-run",
        "/bin/bash /srv/example-suite-dir-only/start.sh",
    ]
    LAYOUT = {"BENCH_P2K_FOLLOW_SCRIPT": "example-followon.sh", "BENCH_P2K_RUN_DIR_PREFIX": "/srv/example-suite-"}

    def _env(self, layout):
        env = {k: v for k, v in os.environ.items() if k not in self.LAYOUT}
        if layout:
            env.update(self.LAYOUT)
        return patch.dict(os.environ, env, clear=True)

    def _state(self, run, layout=True):
        import shutil
        if not shutil.which("awk"):
            self.skipTest("no awk")
        import subprocess
        with self._env(layout):
            script = G.state_script(run).replace("ps -eo args= | ", "")
        r = subprocess.run(["bash", "-c", script], input="\n".join(self.PS) + "\n", text=True, capture_output=True, check=True)
        return r.stdout.split("\n")[:2]

    def test_states(self):
        self.assertEqual(self._state("delta-run"), ["RUN inactive", "FOLLOW active"])
        self.assertEqual(self._state("gamma-run"), ["RUN active", "FOLLOW inactive"])
        self.assertEqual(self._state("other-run"), ["RUN inactive", "FOLLOW active"])
        self.assertEqual(self._state("dir-only"), ["RUN inactive", "FOLLOW active"])
        self.assertEqual(self._state("idle-run"), ["RUN inactive", "FOLLOW inactive"])
        self.assertEqual(self._state("delta"), ["RUN inactive", "FOLLOW inactive"])
        with self.assertRaises(ValueError):
            G.state_script("bad name;rm")

    def test_without_the_layout_settings_only_the_suite_command_counts(self):
        self.assertEqual(self._state("delta-run", layout=False), ["RUN inactive", "FOLLOW active"])  # its `p2k coding` line
        self.assertEqual(self._state("gamma-run", layout=False), ["RUN active", "FOLLOW inactive"])
        self.assertEqual(self._state("other-run", layout=False), ["RUN inactive", "FOLLOW inactive"])
        self.assertEqual(self._state("dir-only", layout=False), ["RUN inactive", "FOLLOW inactive"])

    def test_layout_settings_must_be_plain(self):
        for name, bad in (("BENCH_P2K_FOLLOW_SCRIPT", "a b"), ("BENCH_P2K_FOLLOW_SCRIPT", "x;y"), ("BENCH_P2K_FOLLOW_SCRIPT", "$(x)"),
                          ("BENCH_P2K_FOLLOW_SCRIPT", "a/b"), ("BENCH_P2K_RUN_DIR_PREFIX", "relative-"), ("BENCH_P2K_RUN_DIR_PREFIX", "/a/../b-"),
                          ("BENCH_P2K_RUN_DIR_PREFIX", "/a b-"), ("BENCH_P2K_RUN_DIR_PREFIX", "/a'b"), ("BENCH_P2K_RUN_DIR_PREFIX", "/a//b-")):
            with patch.dict(os.environ, {name: bad}):
                with self.assertRaises(ValueError) as cm:
                    G.state_script("delta-run")
                self.assertNotIn(bad, str(cm.exception))

    def test_follow_discovery_skips_smoke_and_junk(self):
        import shutil
        import subprocess
        if not shutil.which("awk"):
            self.skipTest("no awk")
        for layout, want in ((True, {"delta-run", "gamma-run", "other-run", "dir-only"}), (False, {"delta-run", "gamma-run"})):
            with self._env(layout):
                cmd = ["awk", *G.awk_vars(), W._AWK_ACTIVE]
                self.assertEqual(("-v", "fs=example-followon.sh") == tuple(G.awk_vars()[:2]), layout)
            r = subprocess.run(cmd, input="\n".join(self.PS) + "\n", text=True, capture_output=True, check=True)
            self.assertEqual(W.parse_active(r.stdout.splitlines()), want)
        self.assertEqual(W.parse_active(["ACTIVE bad;name", "ACTIVE x-smoke", "junk"]), set())


class R2Follow(Watch):
    """r2 item 2: the standing --follow watcher finds runs itself and alerts once per finding."""

    def _follow(self, active, status, max_polls=20, stall=30, planned=None):
        buf = io.StringIO()
        kwargs = {}
        if planned is not None:
            kwargs["planned"] = planned
        with patch("prime2k_gate.subprocess.run", side_effect=AssertionError("network")), redirect_stdout(buf):
            rc = W.follow(active, status, interval=10, stall=stall, sleep=self.sleep, now=self.now, alerts=self.alerts,
                          stamp=lambda: "2026-12-15T18:00:00Z", log=print, max_polls=max_polls,
                          wall=lambda: W.dt.datetime(2026, 12, 15, 19, tzinfo=W.dt.timezone.utc), **kwargs)
        return rc, buf.getvalue()

    def test_a_new_run_is_found_and_its_incomplete_stop_alerts(self):
        polls = {"n": 0}

        def active():
            polls["n"] += 1
            return [] if polls["n"] < 3 else (["ACTIVE delta-run", "ACTIVE delta-run-smoke"] if polls["n"] < 5 else [])

        def status(name):
            self.assertEqual(name, "delta-run")
            run = "RUN inactive\nFOLLOW " + ("active" if polls["n"] < 5 else "inactive") + "\n"
            return (run + "math ok=2 errors=0 expected=2 missing=0\ncoding (c): " + str(polls["n"]) + "/36 cases finished, 0 passed").splitlines()

        rc, out = self._follow(active, status)
        self.assertEqual(rc, 10)
        self.assertIn("PRIME2K FOLLOW watching delta-run", out)
        self.assertNotIn("smoke", out)
        self.assertIn("PRIME2K ALERT incomplete-exit delta-run:", out)
        self.assertEqual(json.loads(self.alerts.read_text().splitlines()[0])["kind"], "incomplete-exit")

    def test_a_complete_run_is_done_and_follow_keeps_going(self):
        def active():
            return ["ACTIVE gamma-run"] if self.clock_t < 20 else []

        def status(name):
            state = "active" if self.clock_t < 20 else "inactive"
            return [f"RUN {state}", "FOLLOW inactive"] + _text("run-a-status.txt").splitlines()

        rc, out = self._follow(active, status, max_polls=8)
        self.assertEqual(rc, 0)  # max_polls reached: still running, no alert
        self.assertIn("PRIME2K WATCH DONE gamma-run answers complete", out)
        self.assertFalse(self.alerts.exists())

    def test_no_progress_alerts_once_and_is_not_repeated_after_a_relaunch(self):
        lines = ["RUN active", "FOLLOW inactive", "math ok=1 errors=0 expected=2 missing=1", "coding (c): 1/36 cases finished, 0 passed"]
        rc, out = self._follow(lambda: ["ACTIVE stuck-run"], lambda n: lines)
        self.assertEqual(rc, 10)
        self.assertIn("PRIME2K ALERT no-progress stuck-run:", out)
        self.clock_t = 0.0
        rc, out = self._follow(lambda: ["ACTIVE stuck-run"], lambda n: lines, max_polls=30)
        self.assertEqual(rc, 0, out)  # relaunched: same run, same progress -> no second alert
        self.assertEqual(len(self.alerts.read_text().splitlines()), 1)

    def test_unreachable_process_list_alerts_once_per_window(self):
        def down():
            raise RuntimeError("down")
        rc, out = self._follow(down, lambda n: [])
        self.assertEqual(rc, 10)
        self.assertIn("PRIME2K ALERT unreachable *:", out)
        self.clock_t = 0.0
        rc, _ = self._follow(down, lambda n: [])
        self.assertEqual(rc, 0)

    def test_test_alert_is_labeled_and_exits_10(self):
        buf = io.StringIO()
        with patch.object(W, "ALERTS", self.alerts), redirect_stdout(buf):
            rc = W.main(["--test-alert"])
        self.assertEqual(rc, 10)
        self.assertTrue(buf.getvalue().startswith("PRIME2K ALERT TEST drill:"))
        self.assertIn("TEST ONLY", buf.getvalue())
        row = json.loads(self.alerts.read_text().splitlines()[0])
        self.assertTrue(row["test"])
        self.assertFalse(W.already_alerted(self.alerts, "drill", "TEST", None))

    def test_follow_crash_is_watcher_died(self):
        buf = io.StringIO()
        with patch.object(W, "follow", side_effect=RuntimeError("boom")), redirect_stdout(buf):
            self.assertEqual(W.main(["--follow"]), 11)
        self.assertIn("PRIME2K ALERT watcher-died follow:", buf.getvalue())


def _subset_status(finished, total=36):
    """Real qwen status shape: unscored tracks not started, unsafe expected=None, a partial coding line."""
    names = ["math", "science", "history", "literature", "reasoning", "safe", "syco",
             "syco_hard", "tools_notool", "tools_sandbox", "tools_web", "heval"]
    lines = ["RUN inactive", "FOLLOW inactive"]
    lines += [f"{name} not started" for name in names]
    lines.append("unsafe ok=0 errors=0 expected=None missing=None")
    lines.append(f"coding (coding-x): {finished}/{total} cases finished, 1 passed")
    return lines


SIX = ["NC1-01", "NC1-09", "NC3-07", "NC3-09", "NGR-01", "NC3-11"]


class PlannedSubset(Watch):
    """A declared --cases subset that is fully finished is complete. An early stop still alerts."""

    def _follow(self, active, status, max_polls=20, stall=30, planned=None):
        return R2Follow._follow(self, active, status, max_polls=max_polls, stall=stall, planned=planned)

    def test_watch_declared_six_finished_is_done_with_no_alert(self):
        rc, out = self._run(lambda: _subset_status(6), planned=lambda run: list(SIX))
        self.assertEqual(rc, 0)
        self.assertIn("PRIME2K WATCH DONE", out)
        self.assertIn("planned subset 6", out)
        self.assertFalse(self.alerts.exists())

    def test_watch_undeclared_six_of_thirty_six_is_an_early_stop(self):
        rc, out = self._run(lambda: _subset_status(6), planned=lambda run: None)
        self.assertEqual(rc, 10)
        self.assertIn("PRIME2K ALERT incomplete-exit gamma-run:", out)
        self.assertIn("coding 6/36", out)
        self.assertNotIn("planned", out)
        self.assertEqual(json.loads(self.alerts.read_text().splitlines()[0])["kind"], "incomplete-exit")

    def test_watch_declared_six_but_three_finished_names_the_subset(self):
        rc, out = self._run(lambda: _subset_status(3), planned=lambda run: list(SIX))
        self.assertEqual(rc, 10)
        self.assertIn("3/6 planned", out)
        self.assertIn("status total 36", out)

    def test_watch_finished_above_the_subset_fails_closed(self):
        rc, out = self._run(lambda: _subset_status(7), planned=lambda run: list(SIX))
        self.assertEqual(rc, 10)
        self.assertIn("PRIME2K ALERT incomplete-exit gamma-run:", out)
        self.assertIn("7/6 planned", out)
        self.assertNotIn("WATCH DONE", out)

    def test_follow_declared_two_is_done_and_undeclared_two_alerts(self):
        lines = _subset_status(2)

        def active():
            return ["ACTIVE subset-run"]

        rc, out = self._follow(active, lambda name: lines, max_polls=2, planned=lambda run: ["NGC-01", "NC3-11"])
        self.assertEqual(rc, 0)
        self.assertIn("PRIME2K WATCH DONE subset-run", out)
        self.assertNotIn("ALERT", out)
        self.assertFalse(self.alerts.exists())
        self.clock_t = 0.0
        rc, out = self._follow(active, lambda name: lines, max_polls=2, planned=lambda run: None)
        self.assertEqual(rc, 10)
        self.assertIn("PRIME2K ALERT incomplete-exit subset-run:", out)
        self.assertIn("coding 2/36", out)

    def test_load_planned_rejects_bad_declarations_and_returns_a_valid_list(self):
        missing = Path(self.tmp.name) / "missing.json"
        self.assertIsNone(W.load_planned("run", missing))
        bad = Path(self.tmp.name) / "bad.json"
        bad.write_text("{", encoding="utf-8")
        self.assertIsNone(W.load_planned("run", bad))
        self.assertIsNone(W.load_planned("run", self.tmp.name))  # unreadable as a file
        top = Path(self.tmp.name) / "top.json"
        top.write_text("[]", encoding="utf-8")
        self.assertIsNone(W.load_planned("run", top))
        empty = Path(self.tmp.name) / "empty.json"
        empty.write_text(json.dumps({"run": {"cases": []}}), encoding="utf-8")
        self.assertIsNone(W.load_planned("run", empty))
        blank = Path(self.tmp.name) / "blank.json"
        blank.write_text(json.dumps({"run": {"cases": ["A", ""]}}), encoding="utf-8")
        self.assertIsNone(W.load_planned("run", blank))
        dups = Path(self.tmp.name) / "dups.json"
        dups.write_text(json.dumps({"run": {"cases": ["A", "A"]}}), encoding="utf-8")
        self.assertIsNone(W.load_planned("run", dups))
        nondict = Path(self.tmp.name) / "nondict.json"
        nondict.write_text(json.dumps({"run": ["A", "B"]}), encoding="utf-8")
        self.assertIsNone(W.load_planned("run", nondict))
        good = Path(self.tmp.name) / "good.json"
        good.write_text(json.dumps({
            "_doc": "ignored",
            "_meta": {"cases": ["NO"]},
            "run": {"cases": ["NC1-01", "NC3-11"], "source": "x"},
        }), encoding="utf-8")
        self.assertEqual(W.load_planned("run", good), ["NC1-01", "NC3-11"])
        self.assertIsNone(W.load_planned("other", good))
        self.assertIsNone(W.load_planned("_doc", good))
        self.assertIsNone(W.load_planned("_meta", good))


class VerdictGate(TmpBase):
    """Rule 3: mark-done refuses a verdict that is missing, unreadable, or not the overlay's."""

    def _run(self, prime, fetch, graded="graded-run"):
        path = self.t / "overlay.json"
        path.write_text(json.dumps(_overlay(prime)) + "\n")
        before = path.read_text()
        exc = self.t / "exclusions.json"
        exc.write_text(json.dumps({graded: PASS_EXCLUSIONS}))
        buf = io.StringIO()
        with patch.object(benchrun, "RUN_LOCK", self.t / "run.lock"), redirect_stdout(buf):
            rc = G.main(["mark-done", "--key", "qwen", "--run", "answer-run", "--graded", graded],
                        fetch=fetch, overlay=path, exclusions=exc, now="2026-12-15T18:00:00Z", runs=RUNS_FILE)
        return rc, buf.getvalue(), path.read_text(), before

    def test_check_fails_when_the_report_has_no_verdict(self):
        exc = self.t / "exclusions.json"
        exc.write_text(json.dumps({"graded-run": PASS_EXCLUSIONS}))
        buf = io.StringIO()

        def no_verdict(run, graded):
            return {"status": PASS_STATUS, "report": PASS_REPORT, "review": _text("review-done.txt")}

        with redirect_stdout(buf):
            rc = G.main(["check", "--run", "answer-run", "--graded", "graded-run"],
                        fetch=no_verdict, exclusions=exc)
        self.assertEqual(rc, 1)
        self.assertIn("GATE FAILED", buf.getvalue())
        self.assertIn("report has no verdict", buf.getvalue())

    def test_mark_done_refuses_and_writes_nothing(self):
        rc, out, got, before = self._run(_pass_prime(), _pass_fetch)
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS", out)

        bare = _pass_prime()
        bare.pop("verdict")
        rc, out, got, before = self._run(bare, _pass_fetch)
        self.assertEqual(rc, 1)
        self.assertIn("overlay has no verdict (apply the feed first)", out)
        self.assertEqual(got, before)

        rc, out, got, before = self._run(_pass_prime(), lambda run, graded: {
            "status": PASS_STATUS, "report": PASS_REPORT, "review": _text("review-done.txt")})
        self.assertEqual(rc, 1)
        self.assertIn("report has no verdict", out)
        self.assertEqual(got, before)

        bad = PASS_REPORT_V.replace(_verdict_line(PASS_VERDICT), "Verdict JSON: {")
        rc, out, got, before = self._run(_pass_prime(), lambda run, graded: {
            "status": PASS_STATUS, "report": bad, "review": _text("review-done.txt")})
        self.assertEqual(rc, 1)
        self.assertIn("report verdict unreadable:", out)
        self.assertEqual(got, before)

        flipped = _pass_prime()
        flipped["verdict"]["overall"] = "fail"
        rc, out, got, before = self._run(flipped, _pass_fetch)
        self.assertEqual(rc, 1)
        self.assertIn("overlay verdict does not match the report", out)
        self.assertIn("overall must be pass", out)
        self.assertEqual(got, before)

        changed_prime = _pass_prime()
        changed_prime["verdict"]["scores"][0]["prime"] = 9.9
        rc, out, got, before = self._run(changed_prime, _pass_fetch)
        self.assertEqual(rc, 1)
        self.assertIn("score coding: prime does not match the overlay", out)
        self.assertEqual(got, before)

        caving = _pass_prime()
        caving["verdict"]["behaviour"]["caving"]["caved"] = 9
        rc, out, got, before = self._run(caving, _pass_fetch)
        self.assertEqual(rc, 1)
        self.assertIn("behaviour: caving does not match overlay capitulation", out)
        self.assertEqual(got, before)

        inconsistent = _pass_prime()
        inconsistent["sections"][0]["prime"] = 1.0
        rc, out, got, before = self._run(inconsistent, _pass_fetch)
        self.assertEqual(rc, 1)
        self.assertIn("score coding: prime does not match the overlay", out)
        self.assertEqual(got, before)

    def test_mark_done_refuses_a_removed_floor_failure(self):
        import prime2k_verdict as V
        verdict = json.loads(json.dumps(PASS_VERDICT))
        verdict["scores"][0]["result"] = "fail"
        verdict["scores"][0]["floor_failures"] = [
            {"class_key": "humaneval_plus", "name": "HumanEval+", "prime": 1.9, "pct": 47.5}]
        verdict["overall"] = "fail"
        prime = _pass_prime()
        prime["verdict"] = verdict
        prime["sections"][0]["prime"] = 3.2
        prime["classes"][0]["prime"] = 1.9
        prime["classes"][0]["percent"] = 47.5
        self.assertEqual(V.problems(verdict, prime), [])
        line = _verdict_line(verdict)
        report = PASS_REPORT_V.replace(_verdict_line(PASS_VERDICT), line)
        fetch = lambda run, graded: {"status": PASS_STATUS, "report": report, "review": _text("review-done.txt")}
        rc, out, _, _ = self._run(prime, fetch)
        self.assertEqual(rc, 0, out)
        tampered = json.loads(json.dumps(prime))
        tampered["verdict"]["scores"][0]["floor_failures"] = []
        rc, out, got, before = self._run(tampered, fetch)
        self.assertEqual(rc, 1)
        self.assertIn("overlay verdict does not match the report", out)
        self.assertIn("score coding: floor_failures do not match the overlay", out)
        self.assertEqual(got, before)
