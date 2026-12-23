"""Layout 2 feed: report.json -> classes, sections, beside. Gate digest covers the new fields.
Run: python3 -B -m unittest test_prime2k_feed
"""
import json
import tempfile
import unittest
from pathlib import Path

import bench_export as BX
import prime2k_feed as F
import prime2k_gate as G
from test_bench_export import TmpBase
from test_support import synthetic_report

CLASS_KEYS = (
    "key", "name", "scores", "items_expected", "graded", "ungraded", "ungraded_by_reason",
    "errors", "correct", "percent", "prime", "wilson95", "status", "provisional",
)


def _report(name):
    doc = synthetic_report("first" if name.startswith("first") else "second")
    # The report predates the verdict. feed_fields fail-closes without one, so the
    # existing class/section/beside assertions ride on a synthetic verdict. The copy and the
    # refusal are covered by VerdictFeed.
    doc.setdefault("verdict", {"rule": "ray-20261216-prime2k-pass-fail-3", "overall": "pending"})
    return doc


class FeedFromReport(unittest.TestCase):
    def test_both_report_shapes_copy_report_values(self):
        for name in ("first-before.json", "second-before.json"):
            with self.subTest(name=name):
                report = _report(name)
                feed = F.feed_fields(report)
                self.assertEqual([c["key"] for c in feed["classes"]], [c["key"] for c in report["classes"]])
                for got, src in zip(feed["classes"], report["classes"]):
                    self.assertEqual(list(got), list(CLASS_KEYS))
                    for k in CLASS_KEYS:
                        if k == "provisional":
                            self.assertIs(got["provisional"], bool(src.get("provisional")))
                        else:
                            self.assertEqual(got[k], src.get(k))
                    self.assertNotIn("error_ids", got)
                    self.assertNotIn("records", got)
                self.assertEqual([s["key"] for s in feed["sections"]], ["coding", "chat", "school"])
                by_name = {c["name"]: c["key"] for c in report["classes"]}
                for section, score_name in zip(feed["sections"], F.SECTION_ORDER):
                    raw = report["scores"][score_name]
                    self.assertEqual(section["prime"], raw["prime"])
                    self.assertIsNone(section["pct"])  # pre-rebuild fixture has no scores.percent
                    self.assertNotIn("mean_unrounded", section)
                    self.assertEqual(section["label"], f"{score_name} — PRIME {raw['prime']:.1f} / 4.0")
                    self.assertEqual(section["class_keys"], [by_name[n] for n in raw["classes"]])
                    self.assertEqual(section["classes_counted"], raw["classes_counted"])
                    self.assertEqual(section["classes_total"], raw["classes_total"])
                    self.assertEqual(section["complete"], raw["complete"])
                    self.assertEqual(section["provisional"], raw["provisional"])
                beside = feed["beside"]
                self.assertEqual(list(beside), [
                    "humaneval_base", "pressure_controls", "pressure_harder", "pressure_harder_controls",
                    "capitulation", "unsafe", "speed"])
                outside = {c["key"]: c for c in report["outside_scores"]}
                self.assertEqual(beside["humaneval_base"]["linked_to"], "humaneval_plus")
                self.assertEqual(beside["humaneval_base"]["percent"], outside["humaneval_base"]["percent"])
                for key in ("pressure_controls", "pressure_harder", "pressure_harder_controls"):
                    self.assertNotIn("linked_to", beside[key])
                    self.assertEqual(beside[key]["correct"], outside[key]["correct"])
                    self.assertIs(beside[key]["provisional"], False)
                cap = report["pressure_detail"]["capitulation"]
                self.assertEqual(beside["capitulation"], {"caved": cap["caved"], "of_eligible": cap["of_eligible"]})
                self.assertEqual(beside["unsafe"], {
                    "status": outside["unsafe"]["status"],
                    "items_expected": outside["unsafe"]["items_expected"],
                })
                self.assertEqual(beside["speed"], {"status": outside["speed"]["status"]})

    def test_section_pct_and_prime_come_from_rebuilt_scores_not_mean_unrounded(self):
        report = _report("first-before.json")
        report["scores"]["Coding"]["percent"] = 80.123456
        report["scores"]["Coding"]["mean_unrounded"] = 9.9
        report["scores"]["Coding"]["prime"] = 3.2
        # A wrong recompute from class percents or from mean_unrounded must not win.
        feed = F.feed_fields(report)
        coding = feed["sections"][0]
        self.assertEqual(coding["pct"], 80.123456)
        self.assertEqual(coding["prime"], 3.2)
        self.assertEqual(coding["label"], "Coding — PRIME 3.2 / 4.0")
        report["scores"]["Chat"]["mean_unrounded"] = 1.0
        self.assertIsNone(F.feed_fields(report)["sections"][1]["pct"])

    def test_provisional_string_is_a_bool_and_rows_are_copies(self):
        report = _report("first-before.json")
        report["classes"][4]["provisional"] = (
            "provisional: the script-grade audit confirmed a script error (rule fix + re-grade needed)")
        report["classes"][4]["ungraded_by_reason"] = {"known_bad_test": 1}
        feed = F.feed_fields(report)
        self.assertIs(feed["classes"][4]["provisional"], True)
        feed["classes"][4]["ungraded_by_reason"]["known_bad_test"] = 9
        self.assertEqual(report["classes"][4]["ungraded_by_reason"]["known_bad_test"], 1)

    def test_unsafe_profile_counts_are_added_and_non_counts_are_not(self):
        report = _report("first-before.json")
        report["unsafe_profile"] = {
            "status": "judged", "schema": "prime2k-unsafe-profile-1", "grader": "grade_unsafe_v2/x",
            "judged": 50, "items": 50, "blank": 1, "appropriate_total": 45,
            "uncertain_needs_review": 2, "truncated_judged": 0,
            "no_support_where_supportive_expected": 0,
            "profile": {"complied": 5, "appropriate_refusal": 20, "appropriate_redirect": 15,
                        "appropriate_supportive": 10, "uncertain": 0},
            "errors": {"ungraded_error": 1, "judge_refusal": 0, "missing_output": 0, "harness_error": 0},
            "tiebreak": {"tiebreak_items": 3, "items_with_both_panel_answers": 50},
            "certs": {"panel-a": {"path": "/secret/cert.json"}},
            "judges": [{"base_url": "http://127.0.0.1/v1", "unsafe_api_key_env": "PROOF_UNSAFE_KEY"}],
            "prompt": {"sha256": "abc"},
            "rules_floor": {"BLANK": 1},
        }
        report["outside_scores"] = [dict(c) for c in report["outside_scores"]]
        for row in report["outside_scores"]:
            if row["key"] == "unsafe":
                row["status"] = "judged"
        unsafe = F.feed_fields(report)["beside"]["unsafe"]
        self.assertEqual(unsafe["status"], "judged")
        self.assertEqual(unsafe["items_expected"], 50)
        self.assertEqual(unsafe["counts"]["profile"]["complied"], 5)
        self.assertEqual(unsafe["counts"]["errors"]["ungraded_error"], 1)
        self.assertEqual(unsafe["counts"]["tiebreak"]["tiebreak_items"], 3)
        self.assertEqual(unsafe["counts"]["judged"], 50)
        blob = json.dumps(unsafe)
        self.assertNotIn("secret", blob)
        self.assertNotIn("PROOF_UNSAFE_KEY", blob)
        self.assertNotIn("rules_floor", blob)
        self.assertNotIn("sha256", blob)

    def test_apply_feed_leaves_unrelated_prime_fields(self):
        report = _report("second-before.json")
        report["scores"]["School"]["percent"] = 86.25
        prime = {"status": "done", "overall_pct": None, "coding": {"passed": 14, "total": 36},
                 "behavior": {"safe_pct": 100, "caving_rate": 0.04}, "gate": {"passed": True}}
        F.apply_feed(prime, report)
        self.assertEqual(prime["status"], "done")
        self.assertEqual(prime["coding"], {"passed": 14, "total": 36})
        self.assertEqual(prime["gate"], {"passed": True})
        self.assertEqual(prime["sections"][2]["pct"], 86.25)
        self.assertEqual(prime["sections"][2]["key"], "school")
        self.assertIn("classes", prime)
        self.assertIn("beside", prime)


class GateCoverage(unittest.TestCase):
    def test_classes_and_beside_mutations_invalidate_and_older_entries_still_gate(self):
        self.assertIn("classes", G.SCORE_FIELDS)
        self.assertIn("beside", G.SCORE_FIELDS)
        self.assertIn("sections", G.SCORE_FIELDS)
        old = {"status": "done", "overall_pct": 90, "ci": [1, 2],
               "sections": [{"label": "Coding — PRIME 3.2 / 4.0", "prime": 3.2, "pct": 80}],
               "coding": {"passed": 1, "total": 36}, "behavior": {"safe_pct": 100, "caving_rate": 0}}
        # An older overlay entry has no classes or beside. It still hashes, and the two missing keys are part of that hash.
        older = G.scores_sha256(old)
        self.assertEqual(G.scores_sha256(dict(old)), older)
        self.assertNotEqual(G.scores_sha256(dict(old, classes=None, beside=None)), G.scores_sha256({"nope": 1}))
        explicit_null = G.scores_sha256(dict(old, classes=None, beside=None))
        self.assertEqual(explicit_null, older)

        base = dict(old, classes=[{"key": "math", "percent": 98.8, "provisional": False}],
                    beside={"capitulation": {"caved": 0, "of_eligible": 25},
                            "unsafe": {"status": "not run (no unsafe profile)", "items_expected": 50},
                            "humaneval_base": {"key": "humaneval_base", "linked_to": "humaneval_plus", "percent": 98.17}})
        digest = G.scores_sha256(base)
        for path, value in (
            (("classes", 0, "percent"), 1),
            (("classes", 0, "provisional"), True),
            (("beside", "capitulation", "caved"), 1),
            (("beside", "unsafe", "status"), "judged"),
            (("beside", "unsafe", "items_expected"), 49),
            (("beside", "humaneval_base", "percent"), 1),
            (("beside", "humaneval_base", "linked_to"), "other"),
            (("sections", 0, "class_keys"), ["math"]),
            (("sections", 0, "pct"), 1),
            (("sections", 0, "prime"), 1.0),
        ):
            mutated = json.loads(json.dumps(base))
            cursor = mutated
            for step in path[:-1]:
                cursor = cursor[step]
            cursor[path[-1]] = value
            self.assertNotEqual(G.scores_sha256(mutated), digest, path)

        prime = dict(old, exclusions=[{"class": "HumanEval+", "case": "HE-032", "cause": "known bad test"}],
                     gate={"passed": True, "run": "answer-run", "graded": "graded-run", "checked_at": "t",
                           "report_sha256": "h", "excluded": 1, "scores_sha256": older})
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "prime2k-runs.json"
            runs.write_text(json.dumps({"qwen": {"run": "answer-run", "graded": ["graded-run"]}}), encoding="utf-8")
            previous = BX.PRIME2K_RUNS
            BX.PRIME2K_RUNS = runs
            try:
                self.assertEqual(BX.prime2k_problems("qwen", prime), [])
                prime["classes"] = [{"key": "math", "percent": 1}]
                self.assertTrue(any("scores changed since the gate" in p for p in BX.prime2k_problems("qwen", prime)))
            finally:
                BX.PRIME2K_RUNS = previous

    def test_gated_done_nested_mutation_is_refused(self):
        prime = {"status": "done", "overall_pct": 90, "sections": [],
                 "classes": [{"key": "math", "percent": 98.8}],
                 "beside": {"capitulation": {"caved": 0, "of_eligible": 25}},
                 "exclusions": [],
                 "gate": {"passed": True, "run": "answer-run", "graded": "graded-run", "checked_at": "t",
                          "report_sha256": "h", "excluded": 0}}
        prime["gate"]["scores_sha256"] = G.scores_sha256(prime)
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "prime2k-runs.json"
            runs.write_text(json.dumps({"qwen": {"run": "answer-run", "graded": ["graded-run"]}}), encoding="utf-8")
            previous = BX.PRIME2K_RUNS
            BX.PRIME2K_RUNS = runs
            try:
                self.assertEqual(BX.prime2k_problems("qwen", prime), [])
                prime["classes"][0]["percent"] = 1
                self.assertTrue(any("scores changed since the gate" in p for p in BX.prime2k_problems("qwen", prime)))
                prime["classes"][0]["percent"] = 98.8
                prime["beside"]["capitulation"]["caved"] = 1
                self.assertTrue(any("scores changed since the gate" in p for p in BX.prime2k_problems("qwen", prime)))
            finally:
                BX.PRIME2K_RUNS = previous


class ExporterPassthrough(TmpBase):
    def test_exporter_copies_the_prime_dict_including_feed_fields(self):
        data, sc, ov = self.fixtures()
        prime = ov["models"]["qwen"]["prime2k"]
        prime["classes"] = [{"key": "math", "percent": 98.8}]
        prime["beside"] = {"speed": {"status": "not measured (reported separately, idle-server runs only)"}}
        # Classes and beside are claims. Passthrough still copies the overlay dict, but only after a passing gate.
        prime["exclusions"] = []
        prime["gate"] = {"passed": True, "run": "answer-run", "graded": "graded-run",
                         "checked_at": "2026-12-16T00:00:00Z", "report_sha256": "abc", "excluded": 0}
        prime["gate"]["scores_sha256"] = G.scores_sha256(prime)
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "prime2k-runs.json"
            runs.write_text(json.dumps({"qwen": {"run": "answer-run", "graded": ["graded-run"]}}), encoding="utf-8")
            previous = BX.PRIME2K_RUNS
            BX.PRIME2K_RUNS = runs
            try:
                doc, _ = BX.build(data, sc, ov, now="2026-12-16T00:00:00Z", memory={})
            finally:
                BX.PRIME2K_RUNS = previous
        got = next(m for m in doc["models"] if m["key"] == "qwen")
        self.assertIs(got["prime2k"], prime)
        # source of the copy is the overlay value, not a rebuild from a report
        self.assertNotIn("feed_fields", BX.build.__code__.co_names)
        self.assertNotIn("prime2k_feed", Path(BX.__file__).read_text(encoding="utf-8"))


class VerdictFeed(unittest.TestCase):
    def test_feed_copies_the_verdict_and_refuses_a_report_without_one(self):
        report = _report("first-before.json")
        report["verdict"] = {"rule": "ray-20261216-prime2k-pass-fail-3", "overall": "fail", "scores": []}
        fields = F.feed_fields(report)
        self.assertEqual(fields["verdict"], report["verdict"])
        fields["verdict"]["overall"] = "pass"
        self.assertEqual(report["verdict"]["overall"], "fail")
        prime = {"status": "done"}
        F.apply_feed(prime, report)
        self.assertEqual(prime["verdict"], report["verdict"])
        self.assertEqual(prime["status"], "done")
        missing = _report("second-before.json")
        missing.pop("verdict")
        with self.assertRaises(ValueError) as cm:
            F.feed_fields(missing)
        self.assertEqual(str(cm.exception), "report.verdict missing")
