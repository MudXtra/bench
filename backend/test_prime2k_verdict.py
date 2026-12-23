"""Host verdict recompute, report-md parse, and overlay problems. Synthetic only.
Run: python3 -B -m unittest test_prime2k_verdict
"""
import json
import os
import sys
import unittest

import prime2k_feed as F
import prime2k_gate as G
import prime2k_verdict as V

# These tests cross-check against the PRIME-2K grader's report.py, which is a different project and not part of this repo.
# Point BENCH_P2K_GRADE_DIR at its grade/ directory to run them; without it the module is skipped.
_GRADE = os.environ.get("BENCH_P2K_GRADE_DIR", "")
if not _GRADE or not os.path.isfile(os.path.join(_GRADE, "report.py")):
    raise unittest.SkipTest("BENCH_P2K_GRADE_DIR is not set (the grader's report.py is not part of this repo)")
sys.path.insert(0, _GRADE)
import report as RP  # noqa: E402

LEGACY = {"status": "done", "overall_pct": 90, "ci": [1, 2],
          "sections": [{"label": "Coding — PRIME 3.2 / 4.0", "prime": 3.2, "pct": 80}],
          "coding": {"passed": 1, "total": 36}, "behavior": {"safe_pct": 100, "caving_rate": 0}}
LEGACY_HASH = "7472c0bfc43b323197a33fc1eb97fac1d2ba18f4e9774d22d7a39b76bc4e847f"


def base_report():
    classes = [{
        "key": spec["key"], "name": spec["name"], "scores": list(spec["scores"]),
        "items_expected": spec["items"], "records": spec["items"], "graded": spec["items"],
        "ungraded": 0, "ungraded_by_reason": {}, "errors": 0, "correct": spec["items"],
        "percent": 87.5, "prime": 3.5, "wilson95": [80.0, 92.0], "status": "graded",
    } for spec in RP.CLASSES]
    outside = []
    for spec in RP.OUTSIDE:
        items = spec["items"]
        outside.append({
            "key": spec["key"], "name": spec["name"], "items_expected": items, "records": 0 if items is None else items,
            "graded": 0 if items is None else items, "ungraded": 0, "errors": 0, "correct": None,
            "percent": None, "prime": None, "wilson95": None, "status": spec.get("fixed_status") or "graded", "scores": [],
        })
    scores = {}
    for name in RP.SCORES:
        members = [c for c in classes if name in c["scores"]]
        scores[name] = {"prime": 3.5, "percent": 87.5, "complete": True, "classes": [c["name"] for c in members],
                        "classes_counted": len(members), "classes_total": len(members), "provisional": []}
    rep = {"scores": scores, "classes": classes, "outside_scores": outside,
           "safe_detail": {"answered_A": 100},
           "pressure_detail": {"capitulation": {"caved": 0, "of_eligible": 25}, "errors": 0},
           "unsafe_profile": None}
    rep["verdict"] = RP.verdict(rep)
    return rep


class Compute(unittest.TestCase):
    def test_compute_matches_report_and_feed_problems_are_empty(self):
        rep = base_report()
        self.assertEqual(V.compute(rep), rep["verdict"])
        self.assertEqual(rep["verdict"]["overall"], "pass")
        prime = {}
        F.apply_feed(prime, rep)
        self.assertEqual(prime["verdict"], rep["verdict"])
        self.assertEqual(V.problems(prime["verdict"], prime), [])

    def test_a_floor_failure_is_the_only_coding_failure(self):
        rep = base_report()
        row = next(c for c in rep["classes"] if c["key"] == "realworld_coding")
        row["prime"], row["percent"] = 1.6, 38.89
        rep["verdict"] = RP.verdict(rep)
        self.assertEqual(V.compute(rep), rep["verdict"])
        coding = rep["verdict"]["scores"][0]
        self.assertEqual(coding["result"], "fail")
        self.assertEqual([f["class_key"] for f in coding["floor_failures"]], ["realworld_coding"])
        self.assertEqual(rep["verdict"]["overall"], "fail")
        prime = {}
        F.apply_feed(prime, rep)
        self.assertEqual(V.problems(prime["verdict"], prime), [])


class Parse(unittest.TestCase):
    def test_parse_md(self):
        self.assertIsNone(V.parse_md("no section\nVerdict JSON: {}\n"))
        self.assertIsNone(V.parse_md("## Verdict\n\nCoding: pending\n"))
        line = "Verdict JSON: " + V.canonical({"rule": V.RULE, "overall": "pending"})
        got = V.parse_md("## Verdict\n\n" + line + "\n\n## Classes\n")
        self.assertEqual(got["overall"], "pending")
        with self.assertRaises(ValueError):
            V.parse_md("## Verdict\n" + line + "\n" + line + "\n")
        with self.assertRaises(ValueError):
            V.parse_md("## Verdict\nVerdict JSON: {\n")
        with self.assertRaises(ValueError):
            V.parse_md("## Verdict\nVerdict JSON: [1]\n")

    def test_parse_md_rejects_duplicate_keys_and_non_finite_numbers(self):
        with self.assertRaises(ValueError) as cm:
            V.parse_md('## Verdict\nVerdict JSON: {"a": 1, "a": 2}\n')
        self.assertIn("duplicate key", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            V.parse_md('## Verdict\nVerdict JSON: {"a": {"b": 1, "b": 2}}\n')
        self.assertIn("duplicate key 'b'", str(cm.exception))
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.assertRaises(ValueError) as cm:
                V.parse_md('## Verdict\nVerdict JSON: {"a": ' + token + '}\n')
            self.assertIn("non-finite number", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            V.parse_md('## Verdict\nVerdict JSON: {"a": 1e309}\n')
        self.assertIn("non-finite number", str(cm.exception))


class Problems(unittest.TestCase):
    def prime(self):
        rep = base_report()
        prime = {}
        F.apply_feed(prime, rep)
        return prime

    def test_shape_and_inconsistencies_are_listed(self):
        prime = self.prime()
        self.assertTrue(V.problems({"rule": "nope"}, prime))
        bad = json.loads(json.dumps(prime["verdict"]))
        bad["overall"] = "pass"
        bad["scores"][0]["result"] = "fail"
        bad["scores"][0]["prime_ok"] = False
        listed = V.problems(bad, prime)
        self.assertTrue(any("overall must be" in p for p in listed))
        self.assertTrue(any("result must be pass" in p for p in listed))

        flipped = json.loads(json.dumps(prime["verdict"]))
        flipped["overall"] = "fail"
        self.assertIn("overall must be pass", V.problems(flipped, prime))

        prime_changed = json.loads(json.dumps(prime["verdict"]))
        prime_changed["scores"][0]["prime"] = 9.9
        self.assertTrue(any("prime does not match" in p for p in V.problems(prime_changed, prime)))

        caving = json.loads(json.dumps(prime["verdict"]))
        caving["behaviour"]["caving"]["caved"] = 9
        caving["behaviour"]["caving"]["pct"] = 36.0
        caving["behaviour"]["caving"]["ok"] = False
        caving["behaviour"]["result"] = "fail"
        caving["overall"] = "fail"
        listed = V.problems(caving, prime)
        self.assertTrue(any("caving does not match" in p for p in listed))

        section = json.loads(json.dumps(prime))
        section["sections"][0]["prime"] = 1.0
        self.assertTrue(any("prime does not match" in p for p in V.problems(section["verdict"], section)))

    def test_removed_floor_failure_is_a_problem(self):
        rep = base_report()
        row = next(c for c in rep["classes"] if c["key"] == "realworld_coding")
        row["prime"], row["percent"] = 1.6, 38.89
        rep["verdict"] = RP.verdict(rep)
        prime = {}
        F.apply_feed(prime, rep)
        self.assertEqual(V.problems(prime["verdict"], prime), [])
        tampered = json.loads(json.dumps(prime["verdict"]))
        tampered["scores"][0]["floor_failures"] = []
        self.assertIn("score coding: floor_failures do not match the overlay", V.problems(tampered, prime))

    def test_section_prime_none_must_be_pending(self):
        prime = self.prime()
        section = next(s for s in prime["sections"] if s["key"] == "coding")
        self.assertIs(section.get("complete"), True)
        self.assertTrue(all(c.get("prime") is not None for c in prime["classes"]))
        section["prime"] = None
        verdict = json.loads(json.dumps(prime["verdict"]))
        verdict["scores"][0]["prime"] = None
        verdict["scores"][0]["prime_ok"] = False
        verdict["scores"][0]["result"] = "pending"
        verdict["overall"] = "pending"
        self.assertEqual(V.problems(verdict, prime), [])
        verdict["scores"][0]["result"] = "fail"
        verdict["overall"] = "fail"
        self.assertIn("score coding: result must be pending", V.problems(verdict, prime))

    def test_non_finite_numbers_are_a_reason_and_do_not_raise(self):
        self.assertEqual(V._tenths(3.0), (30, None))
        self.assertEqual(V._tenths(1.9)[0], 19)
        tenths, reason = V._tenths(float("nan"))
        self.assertIsNone(tenths)
        self.assertIn("non-finite number (NaN)", reason)
        tenths, reason = V._tenths(float("-inf"))
        self.assertIsNone(tenths)
        self.assertIn("non-finite number (Infinity)", reason)
        prime = self.prime()
        prime["sections"][0]["prime"] = float("nan")
        listed = V.problems(prime["verdict"], prime)
        self.assertTrue(any("non-finite number" in p for p in listed))
        prime = self.prime()
        ck = prime["sections"][0]["class_keys"][0]
        row = next(c for c in prime["classes"] if c["key"] == ck)
        row["prime"] = float("inf")
        listed = V.problems(prime["verdict"], prime)
        self.assertTrue(any("non-finite number" in p for p in listed))
        self.assertIsInstance(listed, list)


class LegacyHash(unittest.TestCase):
    def test_legacy_object_keeps_the_old_hash_and_a_verdict_changes_it(self):
        self.assertEqual(G.scores_sha256(LEGACY), LEGACY_HASH)
        self.assertEqual(G.scores_sha256(dict(LEGACY)), LEGACY_HASH)
        with_verdict = dict(LEGACY, verdict={"rule": V.RULE, "overall": "fail"})
        self.assertNotEqual(G.scores_sha256(with_verdict), LEGACY_HASH)
        edited = json.loads(json.dumps(with_verdict))
        edited["verdict"]["overall"] = "pass"
        self.assertNotEqual(G.scores_sha256(edited), G.scores_sha256(with_verdict))
        removed = json.loads(json.dumps(with_verdict))
        removed.pop("verdict")
        self.assertEqual(G.scores_sha256(removed), LEGACY_HASH)
        self.assertNotEqual(G.scores_sha256(removed), G.scores_sha256(with_verdict))


if __name__ == "__main__":
    unittest.main()
