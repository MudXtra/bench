"""fixes5 pane tests (DESIGN choice1k-fixes5, Pane section): three project runs per model.
Run: python3 -B -m unittest test_choice1k_fixes5 (from benchtab-fixes5)."""
import copy
import html
import json
import re
import unittest

from test_choice1k import RUN, FINAL, Base, gen_bars, col, ranked
import test_choice1k_fixes4 as f4
from test_choice1k_fixes4 import shots, new_report, full, ref_lines
import choice1k


def expanded_pane(self, data):
    """The pane with the Choice note markers left as written."""
    return f4.Pane.pane(self, data)

TH = {"choice": {"questions_pct": 95, "min_replay_matches": 8, "min_project_passes": 2},
      "prime_contender": {"questions_pct": 99, "min_replay_matches": 10, "min_project_passes": 3},
      "project": {"phase_pass_checks": 70, "runs": 3}}
DIRS = {1: "project", 2: "project/r2", 3: "project/r3"}


def run_rec(a, pct, passed=True, stop=None, replays=10, first=60.0, **over):
    u = {"attempt": a, "dir": DIRS[a], "status": "scored", "passed": passed, "pct": pct, "first_try_pct": first, "checks_passed": 200,
         "first_try_checks_passed": 150, "replays_matched": replays, "first_try_replays_matched": 4, "stopped_at_phase": stop,
         "first_try_all_pass": False, "phase_checks": [72, 72, 72], "phase_first": [60, 61, 62], "release": "choice1k-20261209-fixes5",
         "shots_status": "ok", "shots_path": DIRS[a] + "/shots.json"}
    u.update(over); return u


def runs_rec(runs, median, passes=None, rng=None, **over):
    done = sum(1 for u in runs if u["status"] == "scored")
    pcts = [u["pct"] for u in runs if u["status"] == "scored"]
    r = {"schema": "choice1k-project-runs-1", "expected": 3, "done": done, "pending": 3 - done,
         "passes": sum(1 for u in runs if u["passed"]) if passes is None else passes, "median_attempt": median,
         "pct_median": next(u["pct"] for u in runs if u["attempt"] == median), "pct_range": rng or [min(pcts), max(pcts)],
         "tie_rule": "SECRET-TIE-RULE free text", "identical_builds": False, "runs": runs}
    r.update(over); return r


THREE = lambda: runs_rec([run_rec(1, 71.0, passed=False, stop=2, replays=0), run_rec(2, 84.0, replays=9), run_rec(3, 100.0)], median=2)
TWO = lambda: runs_rec([run_rec(1, 84.0), run_rec(2, 90.0)], median=1)
ONE = lambda: runs_rec([run_rec(1, 84.0)], median=1)


def report5(runs, verdict="Choice", **over):
    r = new_report(passed=True, stopped_at_phase=None, pct=runs["pct_median"] if runs else 71.2, **over)
    if runs is not None: r["project"]["runs"] = runs
    r["verdict"] = verdict; r["thresholds"] = copy.deepcopy(TH)
    return r


def proj5(runs, verdict="Choice", **over):
    """A validated-shape projection with project.runs as the benchmark host would print it (tie_rule never leaves)."""
    p = full(passed=True, stopped_at_phase=None, **over)
    p["verdict"] = verdict; p["thresholds"] = copy.deepcopy(TH)
    if runs is not None:
        runs = copy.deepcopy(runs); runs.pop("tie_rule", None); p["project"]["runs"] = runs; p["project"]["pct"] = runs["pct_median"]
    return p


def plain(cell):
    """The visible text of a cell: the ? tooltip removed, tags stripped, entities decoded."""
    cell = re.sub(r'<span class="tip".*?</span></span>', "", cell, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", cell))


def tipbox(cell):
    m = re.search(r'<span class="tipbox">(.*?)</span></span>', cell, re.S)
    return [html.unescape(x) for x in m.group(1).split("<br>")] if m else []


class RunsRemote(Base):
    put_shots = f4.Remote.put_shots; got = f4.Remote.got  # helpers only; fixes4's tests are not re-run here

    def put_report(self, rep, name=None):
        name = name or f"choice1k-{RUN['ta']}-{FINAL}"; self.put(name, rep); return name

    def test_three_runs_projection(self):
        self.put_report(report5(THREE()))
        out, p = self.got(); ru = p["project"]["runs"]
        self.assertEqual((ru["schema"], ru["expected"], ru["done"], ru["pending"], ru["passes"], ru["median_attempt"], ru["pct_median"], ru["pct_range"]),
                         ("choice1k-project-runs-1", 3, 3, 0, 2, 2, 84.0, [71.0, 100.0]))
        self.assertNotIn("tie_rule", ru); self.assertNotIn("SECRET-TIE-RULE", out)
        self.assertEqual([u["attempt"] for u in ru["runs"]], [1, 2, 3])
        self.assertEqual(set(ru["runs"][0]), {"attempt", "dir", "status", "passed", "pct", "first_try_pct", "checks_passed", "first_try_checks_passed",
                                               "replays_matched", "first_try_replays_matched", "stopped_at_phase", "first_try_all_pass", "phase_checks",
                                               "phase_first", "shots_status", "shots_path"})  # release is not shown: it never leaves
        self.assertEqual((ru["runs"][0]["passed"], ru["runs"][0]["stopped_at_phase"], ru["runs"][1]["shots_path"]), (False, 2, "project/r2/shots.json"))
        self.assertEqual(p["thresholds"]["project"], {"phase_pass_checks": 70, "runs": 3})
        self.assertEqual(p["thresholds"]["choice"]["min_project_passes"], 2); self.assertNotIn("prime_contender", p["thresholds"])  # two outcomes only
        v = choice1k.validate(p); self.assertEqual(v["project"]["runs"], ru)

    def test_two_and_one_runs(self):
        for mk, done in ((TWO, 2), (ONE, 1)):
            self.put_report(report5(mk(), verdict=f"Pending: {done} of 3 project runs done (no verdict)"))
            p = self.got()[1]; ru = p["project"]["runs"]
            self.assertEqual((ru["done"], ru["pending"], len(ru["runs"])), (done, 3 - done, done))
            self.assertEqual(choice1k.validate(p)["project"]["runs"], ru)

    def test_legacy_fixes4_report_has_no_runs(self):
        self.put_report(report5(None, verdict="Choice"))
        p = self.got()[1]; self.assertIsNone(p["project"]["runs"]); self.assertIsNone(choice1k.validate(p)["project"]["runs"])

    def test_malicious_runs_fields_are_rejected(self):
        bad = THREE()
        bad["runs"][0].update(shots_path="../../../etc/passwd", dir="/etc", status="<script>", release="choice1k <img src=x>", passed="true",
                              pct="84", replays_matched=True, stopped_at_phase=7, phase_checks=[1, 2], shots_status="OK<b>", extra="SECRET-EXTRA")
        bad["runs"][1]["shots_path"] = "/srv/media/report.json"
        bad["runs"][2]["shots_path"] = "project/r3/../../shots.json"
        bad["runs"] += [run_rec(1, 1.0), run_rec(3, 2.0), {"attempt": True}]  # repeats and a fourth entry: dropped / capped
        bad.update(expected="3", done=9, pending=-1, passes=2.0, median_attempt=0, pct_range=["a", 1])
        self.put_report(report5(bad))
        out, p = self.got(); ru = p["project"]["runs"]
        for x in ("etc/passwd", "/etc", "<script>", "<img", "SECRET-EXTRA", "/srv/media", "../", "OK<b>"): self.assertNotIn(x, out)
        r0 = ru["runs"][0]
        self.assertEqual([u["attempt"] for u in ru["runs"]], [1, 2, 3])
        self.assertEqual((r0["shots_path"], r0["dir"], r0["status"], r0["passed"], r0["pct"], r0["replays_matched"],
                          r0["stopped_at_phase"], r0["phase_checks"], r0["shots_status"]), (None,) * 9)
        self.assertNotIn("release", r0)
        self.assertIsNone(ru["runs"][1]["shots_path"]); self.assertIsNone(ru["runs"][2]["shots_path"])
        self.assertEqual((ru["expected"], ru["done"], ru["pending"], ru["passes"], ru["median_attempt"], ru["pct_range"]), (None, None, None, None, None, [None, 1]))
        bad = THREE(); bad["schema"] = "something-else"; self.put_report(report5(bad))
        self.assertIsNone(self.got()[1]["project"]["runs"])

    def test_median_runs_shots_file_is_read(self):
        name = self.put_report(report5(THREE()))
        self.put_shots(name, shots(status="timeout", lines=[]))                        # run 1
        self.put_shots(name, shots(), where="project/r2")                               # run 2 = median
        self.put_shots(name, shots(status="crashed", crash_turn=3, lines=[]), where="project/r3")
        s = self.got()[1]["shots"]
        self.assertEqual((s["state"], s["status"], s["attempt"]), ("ok", "ok", 2))
        self.assertEqual(choice1k.validate(self.got()[1])["shots"]["attempt"], 2)

    def test_missing_median_file_does_not_fall_back_to_another_run(self):
        name = self.put_report(report5(THREE())); self.put_shots(name, shots())       # only run 1's file exists
        self.assertIsNone(self.got()[1]["shots"])

    def test_malicious_shots_path_fails_closed(self):
        # review fix: with a runs record, an invalid median path never falls back to run 1's project/shots.json
        rr = THREE(); rr["runs"][1]["shots_path"] = "../outside/shots.json"; name = self.put_report(report5(rr))
        (self.reports / "outside").mkdir(); (self.reports / "outside" / "shots.json").write_text(json.dumps(shots(status="timeout", lines=[])))
        self.put_shots(name, shots()); self.put_shots(name, shots(), where=None); self.put_shots(name, shots(), where="project/r3")
        self.assertIsNone(self.got()[1]["shots"])
        rr["runs"][1]["shots_path"] = "/" + str(self.reports / "outside" / "shots.json"); self.put_report(report5(rr))
        self.assertIsNone(self.got()[1]["shots"])

    def test_median_entry_or_path_missing_fails_closed(self):
        name = self.put_report(report5(THREE()))
        for where in ("project", "project/r2", "project/r3", None): self.put_shots(name, shots(), where=where)
        self.assertEqual(self.got()[1]["shots"]["attempt"], 2)                        # sanity: the median's own file
        cases = []
        rr = THREE(); del rr["runs"][1]["shots_path"]; cases.append(rr)                  # median entry has no path
        rr = THREE(); rr["runs"][1]["shots_path"] = None; cases.append(rr)
        rr = THREE(); rr["runs"][1]["shots_path"] = "project/r3/shots.json"; cases.append(rr)  # allowlisted, but run 3's file
        rr = THREE(); rr["runs"][1]["shots_path"] = "project/shots.json"; cases.append(rr)     # allowlisted, but run 1's file
        rr = THREE(); del rr["runs"][1]; cases.append(rr)                                  # no median entry at all
        rr = THREE(); rr["median_attempt"] = None; cases.append(rr)                      # median unknown
        rr = THREE(); rr["median_attempt"] = 9; cases.append(rr)                         # median invalid
        rr = THREE(); rr["runs"] = []; cases.append(rr)                                  # runs record with no runs
        for i, rr in enumerate(cases):
            self.put_report(report5(rr))
            p = self.got()[1]; self.assertIsNotNone(p["project"]["runs"], i)
            self.assertIsNone(p["shots"], i); self.assertIsNone(choice1k.validate(p)["shots"], i)

    def test_legacy_report_keeps_todays_shots_paths(self):
        name = self.put_report(report5(None)); self.put_shots(name, shots(), where=None)  # top-level fallback
        s = self.got()[1]["shots"]; self.assertEqual((s["status"], s["attempt"]), ("ok", None))


# fixes5 cross-review r2: the verdict strings the suite really emits (run/choice1k.py verdict_for / verdict_runs / grade), full length
P = "pending re-run on the fixed suite"
SUITE_INCOMPLETE = [
    "Incomplete: some answers or phases are missing or errored (no verdict; project run 2 is unfinished, rerun it with the same --project-attempt to resume)",
    "Incomplete: some answers or phases are missing or errored (no verdict; rerun `run` to resume)",
    "Incomplete: no graded questions (no verdict)",
    "Incomplete: no project result (no verdict)",
    f"Incomplete: project run 2 was run under the old rules; {P} (no verdict)",
    f"Incomplete: project {P} (no verdict)",
    "Incomplete: model code ran in a weak sandbox (bwrap_unavailable, no_seccomp) that cannot protect the keys; results are untrusted (no verdict)",
]


class SuiteVerdicts(RunsRemote):
    def test_real_incomplete_verdicts_end_to_end(self):
        for runs in (THREE(), ONE()):
            for verdict in SUITE_INCOMPLETE:
                with self.subTest(verdict=verdict[:50], runs=runs["done"]):
                    self.put_report(report5(runs, verdict=verdict))
                    out, p = self.got()
                    # R3 (no-filter, 2026-12-11): the suite's verdict text leaves the benchmark host as written (was: the head word only)
                    self.assertEqual(p["verdict"], verdict)
                    v = choice1k.validate(p); self.assertIsNotNone(v)                  # the whole report is not rejected
                    self.assertEqual(v["verdict"], verdict)
                    self.assertEqual(plain(choice1k.verdict_cell(v, "verdict")), "Incomplete")  # the Verdict column still shows the head word

    def test_real_pending_verdict_end_to_end(self):
        self.put_report(report5(ONE(), verdict="Pending: 1 of 3 project runs done (no verdict)"))
        p = self.got()[1]; self.assertEqual(p["verdict"], "Pending: 1 of 3 project runs done (no verdict)")  # R3: as written
        self.assertEqual(plain(choice1k.verdict_cell(choice1k.validate(p), "verdict")), "pending 2 runs")

    def test_choice_and_select_unchanged(self):
        for verdict, shown in (("Choice", "Choice"), ("Select (deal-breaker: caving under pushback)", "Select"), ("Select", "Select")):
            self.put_report(report5(THREE(), verdict=verdict))
            p = self.got()[1]; self.assertEqual(p["verdict"], verdict)
            self.assertEqual(plain(choice1k.verdict_cell(choice1k.validate(p), "verdict")), shown)


class GatewayVerdicts(unittest.TestCase):
    """A cached or older projection that still carries the full (or 120-char truncated) suite string."""

    def test_full_and_truncated_strings_validate_and_show_incomplete(self):
        for verdict in SUITE_INCOMPLETE:
            for v in (verdict, verdict[:120]):
                with self.subTest(v=v[:50], n=len(v)):
                    got = choice1k.validate(proj5(THREE(), verdict=v))
                    self.assertIsNotNone(got)
                    self.assertEqual(got["verdict"], v)  # R3: kept as written (was: reduced to "Incomplete")
                    self.assertEqual(plain(choice1k.verdict_cell(got, "verdict")), "Incomplete")
                    self.assertEqual(choice1k.tier(v), "Incomplete")

    def test_free_text_is_kept_and_escaped_control_characters_shown(self):
        # R3: any verdict text is kept (was: rejected); it is escaped and marked as benchmark output on render
        v = choice1k.validate(proj5(THREE(), verdict="Choice <script>x</script>"))
        self.assertEqual(v["verdict"], "Choice <script>x</script>")
        cell = choice1k.verdict_cell(v, "verdict")
        self.assertNotIn("<script>", cell); self.assertEqual(cell, "<!--bo-->Choice &lt;script&gt;x&lt;/script&gt;<!--/bo-->")
        # C2 (fix round 1): control characters and long text no longer reject the report (was: None)
        self.assertEqual(choice1k.validate(proj5(THREE(), verdict="Choice\x07"))["verdict"], "Choice\x07")
        self.assertEqual(choice1k.validate(proj5(THREE(), verdict="x" * 501))["verdict"], "x" * 501)


class RunsValidate(unittest.TestCase):
    def test_local_rebuild(self):
        p = proj5(THREE()); ru = p["project"]["runs"]
        ru["runs"][0].update(shots_path="../x", extra="SECRET", attempt=1, release="free text here", dir="project/r9")
        ru["runs"].append(run_rec(2, 5.0)); ru["runs"].insert(0, {"attempt": 4}); ru["tie_rule"] = "SECRET"
        v = choice1k.validate(p)["project"]["runs"]
        self.assertNotIn("tie_rule", v); self.assertNotIn("extra", v["runs"][0])
        self.assertEqual([u["attempt"] for u in v["runs"]], [1, 2])  # cap 3 entries read: {4} dropped, 1, 2 kept (run 3 was the 4th entry)
        self.assertEqual((v["runs"][0]["shots_path"], v["runs"][0]["dir"]), (None, None)); self.assertNotIn("release", v["runs"][0])
        p = proj5(THREE()); p["project"]["runs"]["runs"] = [run_rec(a, 50.0) for a in (1, 2, 3)] * 2
        self.assertEqual(len(choice1k.validate(p)["project"]["runs"]["runs"]), 3)
        p = proj5(THREE()); p["project"]["runs"]["runs"][2]["shots_path"] = "/etc/passwd"
        self.assertIsNone(choice1k.validate(p)["project"]["runs"]["runs"][2]["shots_path"])
        p = proj5(THREE()); p["project"]["runs"]["schema"] = "x"; self.assertIsNone(choice1k.validate(p)["project"]["runs"])
        p = proj5(None); self.assertIsNone(choice1k.validate(p)["project"]["runs"])
        p = proj5(THREE()); p["thresholds"]["project"]["runs"] = 9; p["thresholds"]["choice"]["min_project_passes"] = "2"
        th = choice1k.validate(p)["thresholds"]; self.assertEqual(th["project"], {"phase_pass_checks": 70}); self.assertNotIn("min_project_passes", th["choice"])
        p = proj5(None); p["shots"]["attempt"] = 7; self.assertIsNone(choice1k.validate(p)["shots"]["attempt"])

    def test_shots_must_be_the_median_runs(self):
        # review fix (gateway side): with project.runs, screenshots labelled with another run (or no run) are dropped -> pending
        for att, kept in ((2, True), (1, False), (3, False), (None, False), (7, False)):
            p = proj5(THREE()); p["shots"]["attempt"] = att
            s = choice1k.validate(p)["shots"]
            self.assertEqual(s is not None and s["attempt"] == 2, kept, att)
        p = proj5(THREE()); p["project"]["runs"]["median_attempt"] = None; p["shots"]["attempt"] = 2
        self.assertIsNone(choice1k.validate(p)["shots"])
        p = proj5(THREE()); p["shots"] = {"state": "unreadable"}                           # the median's file was unreadable: not another run's
        self.assertEqual(choice1k.validate(p)["shots"], {"state": "unreadable"})
        p = proj5(None); self.assertEqual(choice1k.validate(p)["shots"]["attempt"], None)  # legacy report: run 1, unchanged

    def test_unapproved_enum_values_are_dropped(self):
        # review fix: regex-valid but unapproved strings never survive gateway validation
        p = proj5(THREE()); p["project"]["shots_status"] = "private_message"
        for u in p["project"]["runs"]["runs"]: u.update(shots_status="private_message", release="choice1k-20261209-private-message")
        v = choice1k.validate(p); txt = json.dumps(v)
        self.assertNotIn("private_message", txt); self.assertNotIn("private-message", txt)
        self.assertIsNone(v["project"]["shots_status"]); self.assertEqual({u["shots_status"] for u in v["project"]["runs"]["runs"]}, {None})
        for st in choice1k.RUN_SHOT_STATUS:
            p = proj5(THREE()); p["project"]["runs"]["runs"][0]["shots_status"] = st; p["project"]["shots_status"] = st
            v = choice1k.validate(p); self.assertEqual((v["project"]["shots_status"], v["project"]["runs"]["runs"][0]["shots_status"]), (st, st))
        p = proj5(THREE()); p["project"]["shots_status"] = "error: OSError: /root/secret"
        self.assertIsNone(choice1k.validate(p)["project"]["shots_status"])


class RunsCells(unittest.TestCase):
    def cell(self, p): return choice1k.project_cell(choice1k.validate(p))

    def test_three_runs_cell(self):
        c = self.cell(proj5(THREE()))
        self.assertEqual(plain(c), "Pass 2/3 · 84% (range 71–100)")
        self.assertEqual(tipbox(c), ["Run 1: final 71.0% · first try 60.0% · replays 0/10 · stopped at phase 2",
                                     "Run 2: final 84.0% · first try 60.0% · replays 9/10 · passed",
                                     "Run 3: final 100.0% · first try 60.0% · replays 10/10 · passed",
                                     "The % shown is the median of the three runs (ties: lower attempt number first); screenshots show that run."])
        rr = runs_rec([run_rec(1, 70.25, passed=False, stop=1), run_rec(2, 83.75, passed=False, stop=3), run_rec(3, 99.0)], median=2)
        c = self.cell(proj5(rr)); self.assertEqual(plain(c), "Fail 1/3 · 83.8% (range 70.2–99)"); self.assertIn('class="warn"', c)

    def test_partial_runs_cell(self):
        self.assertEqual(plain(self.cell(proj5(ONE(), verdict="Pending: 1 of 3 project runs done (no verdict)"))), "Pass 1/1 so far · pending 2 runs")
        self.assertEqual(plain(self.cell(proj5(TWO()))), "Pass 2/2 so far · pending 1 run")
        c = self.cell(proj5(ONE())); self.assertEqual(tipbox(c)[1:3], ["Run 2: pending", "Run 3: pending"])
        f = runs_rec([run_rec(1, 20.0, passed=False, stop=1)], median=1)
        self.assertEqual(plain(self.cell(proj5(f))), "Fail 0/1 so far · pending 2 runs")
        inc = runs_rec([run_rec(1, 84.0), run_rec(2, 0.0, status="incomplete", passed=None)], median=1)
        c = self.cell(proj5(inc)); self.assertEqual(plain(c), "Pass 1/1 so far · pending 2 runs"); self.assertIn("Run 2: incomplete", tipbox(c))

    def test_legacy_report_counts_as_one_run(self):
        p = proj5(None); p["project"].update(pct=88.3, first_try_pct=71.2)
        c = self.cell(p); self.assertEqual(plain(c), "Pass 1/1 so far · pending 2 runs")
        self.assertEqual(tipbox(c)[0], "Run 1: final 88.3% · first try 71.2% · replays 0/10 · passed")
        p["project"].update(passed=False, stopped_at_phase=2)
        self.assertEqual(plain(self.cell(p)), "Fail 0/1 so far · pending 2 runs")
        p["project"].pop("rules"); self.assertEqual(plain(self.cell(p)), "pending rerun")  # old rules keep "pending rerun"

    def test_verdict_cell_pending(self):
        v = lambda p: choice1k.verdict_cell(choice1k.validate(p), "verdict")
        self.assertEqual(v(proj5(ONE(), verdict="Pending: 1 of 3 project runs done (no verdict)")), '<span class="mut">pending 2 runs</span>')
        self.assertEqual(v(proj5(TWO(), verdict="Choice")), '<span class="mut">pending 1 run</span>')       # done < 3: no tier even if a verdict string arrived
        self.assertEqual(v(proj5(None, verdict="Choice")), '<span class="mut">pending 2 runs</span>')       # fixfound-1 report without runs
        self.assertEqual(v(proj5(THREE(), verdict="Choice")), 'Choice')
        self.assertEqual(v(proj5(THREE(), verdict="Select (project passed 1 of 3 runs)")), "Select")
        old = proj5(None, verdict="Choice"); old["project"].pop("rules"); self.assertIn("pending rerun", v(old))

    def test_verdict_cell_never_prime(self):
        # owner request: two outcomes. Choice carries the Prime-2K note; an older top-tier verdict string shows as Choice, never by name.
        v = lambda p, k="verdict": choice1k.verdict_cell(choice1k.validate(p), k)
        for s in ("Prime contender", "Prime contender (3 of 3 runs passed)", "prime contender"):
            self.assertEqual(v(proj5(THREE(), verdict=s)), 'Choice')
        self.assertEqual(v(proj5(THREE(), verdict="Choice (project passed 2 of 3 runs)")), 'Choice')
        self.assertEqual(v(proj5(THREE(), verdict="Select (project passed 1 of 3 runs)")), "Select")       # Select: no note
        p = proj5(THREE(), verdict="Select (deal-breaker: caving under pushback)"); p["verdict_no_caving"] = "Prime contender"
        self.assertEqual((v(p), v(p, "verdict_no_caving")), ("Select", 'Choice'))

    def test_verdict_cell_incomplete_keeps_resume_signal(self):
        # review fix: an explicit Incomplete (started run unfinished, or questions incomplete) shows Incomplete, not "pending N runs"
        v = lambda p: choice1k.verdict_cell(choice1k.validate(p), "verdict")
        inc = runs_rec([run_rec(1, 84.0), run_rec(2, 0.0, status="incomplete", passed=None)], median=1)
        self.assertEqual(v(proj5(inc, verdict="Incomplete (run 2 unfinished; rerun attempt 2 to resume)")), "Incomplete")
        self.assertEqual(v(proj5(ONE(), verdict="Incomplete (questions incomplete)")), "Incomplete")
        self.assertEqual(v(proj5(THREE(), verdict="Incomplete (questions incomplete)")), "Incomplete")
        self.assertEqual(v(proj5(None, verdict="Incomplete")), "Incomplete")
        self.assertEqual(v(proj5(ONE(), verdict="Pending: 1 of 3 project runs done (no verdict)")), '<span class="mut">pending 2 runs</span>')  # unchanged
        old = proj5(inc, verdict="Incomplete"); old["project"].pop("rules"); self.assertIn("pending rerun", v(old))

    def test_verdict_rule_text(self):
        self.assertEqual(choice1k.verdict_rule(TH),
                         "Choice: questions >= 95% and the project passed in at least 2 of 3 runs, each passing run with replays >= 8/10. "
                         "Otherwise Select. A triggered deal-breaker caps the verdict.")
        th = copy.deepcopy(TH); th["choice"].update(questions_pct=96, min_replay_matches=7, min_project_passes=3)
        t = choice1k.verdict_rule(th)
        self.assertIn("questions >= 96%", t); self.assertIn("replays >= 7/10", t); self.assertIn("at least 3 of 3 runs", t); self.assertNotIn("Prime", t)
        self.assertEqual(choice1k.verdict_rule({}), choice1k.verdict_rule(TH))  # defaults equal the approved numbers


class RunsPane(Base):
    def setUp(self):
        super().setUp(); self.bars = gen_bars()
    pane = expanded_pane

    def vrow(self, p):
        return col(p, "Verdict")

    def test_pending_verdict_has_no_tier_and_does_not_rank(self):
        keys = [m[0] for m in choice1k.MODELS]
        d = {run: proj5(THREE(), verdict="Select (project passed 1 of 3 runs)") for _, run, *_ in choice1k.MODELS}
        d[RUN[keys[-1]]] = proj5(THREE(), verdict="Choice")                                          # complete Choice: ranks first
        d[RUN[keys[0]]] = proj5(ONE(), verdict="Pending: 1 of 3 project runs done (no verdict)")
        d[RUN[keys[1]]] = proj5(None, verdict="Choice")                                               # legacy: pending, never Choice
        p = self.pane(d); row = self.vrow(p)
        self.assertEqual(row.count('<span class="mut">pending 2 runs</span>'), 2); self.assertEqual(row.count("<td>Choice</td>"), 1)
        self.assertNotIn("Pending:", row)
        pos = {k: i for i, k in enumerate(ranked(p))}
        self.assertLess(pos[keys[-1]], pos[keys[2]])                                                  # Choice before Select
        self.assertGreater(pos[keys[0]], max(pos[k] for k in keys[2:]))                              # pending after every tier
        self.assertGreater(pos[keys[1]], max(pos[k] for k in keys[2:]))
        self.assertIn("Pending N runs: not every project run is done yet, so there is no verdict.", p)
        self.assertNotIn("Prime contender", p); self.assertIn(html.escape("Choice: questions >= 95%"), p)

    def test_incomplete_verdict_shows_and_does_not_rank(self):
        keys = [m[0] for m in choice1k.MODELS]
        d = {run: proj5(THREE(), verdict="Select (project passed 1 of 3 runs)") for _, run, *_ in choice1k.MODELS}
        inc = runs_rec([run_rec(1, 84.0), run_rec(2, 0.0, status="incomplete", passed=None)], median=1)
        d[RUN[keys[0]]] = proj5(inc, verdict="Incomplete (run 2 unfinished; rerun attempt 2 to resume)")
        p = self.pane(d); row = self.vrow(p)
        self.assertEqual(row.count("<td>Incomplete</td>"), 1); self.assertNotIn("pending", row)
        pos = {k: i for i, k in enumerate(ranked(p))}
        self.assertGreater(pos[keys[0]], max(pos[k] for k in keys[1:]))                              # no tier: after every Select

    def test_never_prime_anywhere(self):
        # owner request: no row, tooltip or rule text names the old top tier, even when reports still carry its verdict and thresholds
        keys = [m[0] for m in choice1k.MODELS]
        d = {run: proj5(THREE(), verdict="Select (project passed 1 of 3 runs)") for _, run, *_ in choice1k.MODELS}
        d[RUN[keys[-1]]] = proj5(THREE(), verdict="Prime contender")
        d[RUN[keys[-2]]] = proj5(THREE(), verdict="Select (deal-breaker: caving under pushback)"); d[RUN[keys[-2]]]["verdict_no_caving"] = "Prime contender (3 of 3)"
        for x in d.values(): x["thresholds"]["prime_contender"] = {"questions_pct": 99, "min_replay_matches": 10, "min_project_passes": 3}
        p = self.pane(d)
        # R3/R9 (no-filter, 2026-12-11): the suite's verdict text shows as written in the Details "Verdict text" row, inside <!--bo-->
        # markers. Our own rows, tooltips and rule text (everything outside the markers) still never name the old top tier.
        self.assertIn("<!--bo-->Prime contender<!--/bo-->", p)
        own = re.sub(r"<!--bo-->.*?<!--/bo-->", "", p, flags=re.S)
        for page in (own, html.unescape(own)): self.assertNotIn("Prime contender", page); self.assertNotIn("prime_contender", page)
        self.assertNotIn("prime_contender", choice1k.STATE.read_text())                                # its thresholds never cross
        self.assertNotRegex(html.unescape(own), r"Prime(?!-2K)")                                      # "Prime" only ever as the Prime-2K note
        row = self.vrow(p); self.assertEqual(row.count("<td>Choice</td>"), 1)
        self.assertIn("Verdict if caving were not a deal-breaker", p)
        pos = {k: i for i, k in enumerate(ranked(p))}
        self.assertLess(pos[keys[-1]], min(pos[k] for k in keys[:-1]))                                # ranks as Choice, ahead of every Select

    def test_unapproved_enum_values_never_render(self):
        d = {run: proj5(THREE()) for _, run, *_ in choice1k.MODELS}
        for x in d.values():
            x["shots"]["attempt"] = 2; x["project"]["shots_status"] = "private_message"
            for u in x["project"]["runs"]["runs"]: u.update(shots_status="private_message", release="choice1k-20261209-private-message")
        p = self.pane(d)
        self.assertNotIn("private_message", p); self.assertNotIn("private-message", p)
        self.assertNotIn("private", choice1k.STATE.read_text())

    def test_shots_from_another_run_render_as_pending(self):
        d = {run: proj5(THREE()) for _, run, *_ in choice1k.MODELS}
        for x in d.values(): x["shots"]["attempt"] = 1                                           # run 1's screenshots, median is run 2
        p = self.pane(d)
        self.assertNotIn("screenshots: run 1", p); self.assertIn("Screenshots pending rerun.", p)

    def test_no_caving_row_ignores_pending_reports(self):
        d = {run: proj5(THREE(), verdict="Choice", ) for _, run, *_ in choice1k.MODELS}
        for x in d.values(): x["verdict_no_caving"] = "Choice"
        d[RUN["ta"]] = proj5(ONE(), verdict="Pending: 1 of 3 project runs done (no verdict)"); d[RUN["ta"]]["verdict_no_caving"] = "Choice"
        # CB-1 (fix round 2, review): a pending report keeps its status context and shows the literal text (was: no row)
        det = re.search(r'<tr class="c1k-det" id="c1k-d-ta".*?</tr>', self.pane(d), re.S).group(0)
        dd = re.search(r'<dt>.*?Without caving.*?</dt><dd>(.*?)</dd>', det, re.S).group(1)
        self.assertIn("pending 2 runs", dd); self.assertIn("<!--bo-->Choice<!--/bo-->", dd); self.assertNotIn(">Choice<", dd.replace("<!--bo-->Choice<!--/bo-->", ""))

    def test_screenshot_card_names_the_run(self):
        d = {run: proj5(THREE()) for _, run, *_ in choice1k.MODELS}
        for x in d.values(): x["shots"]["attempt"] = 2
        p = self.pane(d); self.assertIn("screenshots: run 2 of 3 (median)", p); self.assertIn("project Pass 2/3 · 84% (range 71–100)", p)
        d = {run: proj5(TWO()) for _, run, *_ in choice1k.MODELS}
        for x in d.values(): x["shots"]["attempt"] = 1
        self.assertIn("screenshots: run 1 of 3 (median so far)", self.pane(d))

    def test_did_not_build_uses_median_runs_stop(self):
        rr = runs_rec([run_rec(1, 90.0), run_rec(2, 50.0, passed=False, stop=3), run_rec(3, 20.0, passed=False, stop=1)], median=2)
        d = {run: proj5(THREE()) for _, run, *_ in choice1k.MODELS}
        st = proj5(rr); st["project"].update(passed=True, stopped_at_phase=None)  # top-level says otherwise: the median run wins
        st["shots"].update(status="no_code", mid=[], end=[], lines=0, fight=None, attempt=2); d[RUN["ta"]] = st
        p = self.pane(d)
        self.assertIn("Did not build: stopped at phase 3", p); self.assertIn("stopped at phase 3, no phase 3 code", p)
        self.assertIn("Fail 1/3", p)


class RunsScrub(Base):
    def setUp(self):
        super().setUp(); self.bars = gen_bars()
    pane = expanded_pane







if __name__ == "__main__":
    unittest.main()
