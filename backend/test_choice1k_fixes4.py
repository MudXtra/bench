"""fixes4 pane tests (design eac1d954 sections 4-6, CONTRACT I3/I4): rules gating, first-try cell, shots projection and render, scrub.
Run: python3 -m unittest test_choice1k_fixes4 (from benchtab-fixes4)."""
import copy
import html
import json
import re
import unittest
from unittest.mock import patch

from test_choice1k import Base, RUN, FINAL, report, projection, gen_bars, col, ranked
import choice1k

START = "Flick,Flick,Flick,Flick,Slagcoat,Slagcoat,Slagcoat,Slagcoat,Spark Jar,Wet Lash"
FIGHTS = [(1, "Cinder Gnat", 22, "Sear 5"), (2, "Anvil Hulk", 36, "Crust 8"), (3, "Bellows Wyrm", 32, "Sear 6"),
          (4, "Welded Twin", 48, "Crust 8"), (5, "Kilnwarden", 60, "Crust 10, Choke 1")]


def ref_lines(fights=FIGHTS, result="won"):
    """A transcript in the spec formats (SPEC terminal line, PHASE3 replay lines), shaped like showcase_exec output."""
    out, hp, deck = [], 40, START
    for f, name, mx, nxt in fights:
        ehp = mx
        while ehp > 0:
            out.append(f"F{f}/5 {name} HP {ehp}/{mx} | Crust 0 | Next {nxt} | You HP {hp}/40 | Energy 3 | Slag 0 | Sparks 0 | Damp 0 | "
                       f"Hand 5 | Draw 5 | Discard 0 | Soot 0")
            out += ["play Hammerfall+" if f == 5 else "play Flick", "play Spark Jar", "play Wet Lash"]
            ehp -= 14; hp -= 2
            out.append(f"status {'won' if ehp <= 0 else 'ongoing'} hp {hp} ehp {ehp}")
        if f < 5 and fights is FIGHTS:
            out.append("reward Hammerfall/Rivet/Quench" if f < 4 else "reward Blast Furnace/Crucible/Tongs")
            out.append("bank hp 38" if f == 2 else "temper Hammerfall")
            deck += ",Hammerfall"
    out.append(f"end {result} deck {deck}")
    return out


def shots(**over):
    s = {"schema": "choice1k-shots-1", "rules": "fixround-1", "seed": 424242, "policy": "costly", "status": "ok", "crash_turn": None,
         "base": "own", "game_name": "Ashes of the Kiln", "lines": ref_lines()}
    s.update(over); return s


def new_report(**over):
    r = report(graded_at="2026-12-10T10:00:00Z")
    for k in ("forms", "plans", "rules"): r["sections"][k] = dict(r["sections"]["code"])
    r["project"].update(rules="fixround-1", pct=71.2, first_try_pct=48.4, first_try_checks_passed=121, first_try_replays_matched=2, shots_status="ok",
                        rerun={"started": "2026-12-10T08:00:00Z", "finished": "2026-12-10T09:30:00Z", "release": "choice1k-20261209-fixes4",
                               "engine": "Halogen 0.22.4; image SECRET-IMAGE"})
    r["project"]["phases"]["1"].update(first_try_checks_passed=4, public_first="9/16", public_final="16/16", fix_used=True, fix_status="used")
    for k, v in over.items(): r["project"][k] = v
    return r


class Remote(Base):
    """The the benchmark host projection, run locally on a fake REPORT tree."""
    def put_shots(self, name, s, raw=None, where="project"):
        d = self.reports / name / where if where else self.reports / name; d.mkdir(parents=True, exist_ok=True)
        (d / "shots.json").write_text(raw if raw is not None else json.dumps(s))

    def got(self, run=None):
        out = self.remote(); return out, choice1k.parse(out)[run or RUN["ta"]]

    def test_i4_fields_are_whitelisted(self):
        run = RUN["ta"]; self.put(f"choice1k-{run}-rescore-proj2-20261210", new_report())
        out, r = self.got()
        p = r["project"]
        self.assertEqual((p["rules"], p["first_try_pct"], p["first_try_checks_passed"], p["first_try_replays_matched"], p["shots_status"]),
                         ("fixround-1", 48.4, 121, 2, "ok"))
        self.assertEqual(p["phases"]["1"]["public_first"], "9/16"); self.assertIs(p["phases"]["1"]["fix_used"], True)
        self.assertEqual(p["rerun"]["engine"], "Halogen 0.22.4"); self.assertNotIn("SECRET-IMAGE", out)
        self.assertNotIn("detail", p["phases"]["1"]); self.assertNotIn("SECRET-GAME-NAME", out)
        self.assertIsNone(r["shots"])  # no shots.json: pending rerun

    def test_bad_fraction_is_dropped(self):
        run = RUN["ta"]; rep = new_report(); rep["project"]["phases"]["1"]["public_first"] = "9 of 16 <b>"
        self.put(f"choice1k-{run}-{FINAL}", rep)
        self.assertIsNone(self.got()[1]["project"]["phases"]["1"]["public_first"])

    def test_valid_reference_transcript(self):
        run = RUN["ta"]; name = f"choice1k-{run}-{FINAL}"; self.put(name, new_report()); self.put_shots(name, shots())
        out, r = self.got(); s = r["shots"]
        self.assertEqual((s["state"], s["status"], s["invalid"], s["lines"], s["fight"], s["base"], s["seed"]), ("ok", "ok", 0, len(ref_lines()), 5, "own", 424242))
        self.assertTrue(s["mid"][0].startswith("F5/5 Kilnwarden HP 60/60")); self.assertTrue(s["mid"][-1].startswith("status "))
        self.assertTrue(s["end"][-1].startswith("end won deck "))
        self.assertLessEqual(len(s["mid"]) + len(s["end"]), 40)
        self.assertEqual([x for x in s["end"] if x.startswith(("reward", "bank", "temper"))][:2], ["reward Hammerfall/Rivet/Quench", "temper Hammerfall"])
        # R1 (no-filter, 2026-12-11): the model's game name crosses (was: None/"unreviewed" while NAMES_REVIEWED shipped empty)
        self.assertEqual((s["name"], s["name_state"]), ("Ashes of the Kiln", "ok")); self.assertIn("Ashes of the Kiln", out)

    def test_every_line_is_validated_and_long_transcripts_are_cut(self):
        run = RUN["ta"]; name = f"choice1k-{run}-{FINAL}"; self.put(name, new_report())
        bad = ["<script>alert(1)</script>", "play Flick<img src=x>", "192.0.2.75", 'status won hp 1 ehp "0"', "play Soot",
               "F5/5 Kilnwarden HP 60/60 | Crust 0 | Next Sear 8 | You HP 40/40 | Energy 3 | x", "play " + "Flick" * 60, 42, None]
        lines = ref_lines()[:1] + bad + ref_lines()[1:] + ["play Flick"] * 600
        self.put_shots(name, shots(lines=lines))
        out, r = self.got(); s = r["shots"]
        # R2 (no-filter): off-spec lines are still counted, but kept as written (was: replaced by "(line not in the spec format)")
        # C1-A (fix round 1): the counts cover every line of the transcript (was: the first 400 only)
        self.assertEqual(s["lines"], len(lines)); self.assertGreaterEqual(s["invalid"], len(bad))
        self.assertLessEqual(len(s["mid"]) + len(s["end"]), 40)
        self.assertNotIn("(line not in the spec format)", out)
        for x in s["mid"] + s["end"]: self.assertTrue(isinstance(x, str), x)
        # a transcript with no turn line: MID is its first 15 lines, every off-spec line exactly as written (non-strings as JSON)
        self.put_shots(name, shots(lines=bad + ["x" * 900]))
        out, r = self.got(); s = r["shots"]
        self.assertEqual(s["mid"], bad[:7] + ["42", "null", "x" * 900])  # C1-A: the whole line (was: cut at 500)
        self.assertEqual(s["invalid"], len(bad) + 1)

    def test_name_crosses_as_written(self):
        # R1 (no-filter): any non-empty string name crosses whole (C1-A; was: review list + 40-char regex, then a 200-char cap)
        run = RUN["ta"]; name = f"choice1k-{run}-{FINAL}"; self.put(name, new_report())
        long = "A very long free-text name that goes on and on past forty characters"
        cases = [("Ashes of the Kiln", "ok", "Ashes of the Kiln"), ("<script>alert(1)</script>", "ok", "<script>alert(1)</script>"),
                 (long, "ok", long), ("n" * 300, "ok", "n" * 300), (None, "missing", None), ("   ", "missing", None), (42, "missing", None)]
        for raw, state, shown in cases:
            self.put_shots(name, shots(game_name=raw))
            out, r = self.got()
            self.assertEqual((r["shots"]["name_state"], r["shots"]["name"]), (state, shown), raw)
            v = choice1k.validate(r)["shots"]
            self.assertEqual((v["name_state"], v["name"]), (state, shown), raw)

    def test_did_not_build_statuses(self):
        run = RUN["ta"]; name = f"choice1k-{run}-{FINAL}"; self.put(name, new_report())
        for st in ("no_code", "no_run_class", "import_error", "timeout", "crashed"):
            self.put_shots(name, shots(status=st, crash_turn=7 if st == "crashed" else None, lines=ref_lines()[:6] if st == "crashed" else []))
            s = self.got()[1]["shots"]
            self.assertEqual((s["state"], s["status"], s["crash_turn"]), ("ok", st, 7 if st == "crashed" else None))

    def test_unknown_status_or_schema_or_junk_is_unreadable(self):
        run = RUN["ta"]; name = f"choice1k-{run}-{FINAL}"; self.put(name, new_report())
        for s, raw in ((shots(status="exploded"), None), (shots(schema="x"), None), (None, "{oops"), ([1, 2], None)):
            self.put_shots(name, s, raw)
            self.assertEqual(self.got()[1]["shots"], {"state": "unreadable"})

    def test_shots_follow_the_selected_report(self):
        run = RUN["ta"]
        self.put(f"choice1k-{run}-rescore-early", new_report()); self.put_shots(f"choice1k-{run}-rescore-early", shots(status="timeout", lines=[]))
        late = new_report(); self.put(f"choice1k-{run}-rescore-proj2-20261210", dict(late, graded_at="2026-12-11T00:00:00Z"))
        self.put_shots(f"choice1k-{run}-rescore-proj2-20261210", shots(), where=None)  # top-level fallback location
        self.assertEqual(self.got()[1]["shots"]["status"], "ok")


def full(**over):
    """A validated-shape projection with shots, as the benchmark host would print it."""
    s = {"state": "ok", "status": "ok", "crash_turn": None, "base": "own", "seed": 424242, "name": None, "name_state": "unreviewed",
         "mid": ref_lines()[-26:-21], "end": ref_lines()[-6:-1] + [x for x in ref_lines() if x.startswith(("reward", "bank", "temper"))] + ref_lines()[-1:],
         "invalid": 0, "lines": len(ref_lines()), "fight": 5}
    p = projection(); p["project"].update(rules="fixround-1", pct=71.0, first_try_pct=48.0, passed=True, stopped_at_phase=None); p["shots"] = s
    for k, v in over.items():
        if k == "shots": p["shots"] = v
        else: p["project"][k] = v
    return p


class ValidateShots(unittest.TestCase):
    def test_local_recheck(self):
        p = full(); p["shots"]["mid"] = ["<script>x</script>", ref_lines()[0]]; p["shots"]["name"] = "<b>x</b>"; p["shots"]["name_state"] = "ok"
        p["shots"]["status"] = "ok"; p["shots"]["extra"] = "SECRET"; p["shots"]["seed"] = "424242"
        v = choice1k.validate(p)["shots"]
        # R1/R2: kept as written (was: INVALID_LINE token, name None/"invalid"); escaped on render
        self.assertEqual(v["mid"], ["<script>x</script>", ref_lines()[0]]); self.assertEqual((v["name"], v["name_state"]), ("<b>x</b>", "ok"))
        p2 = full(); p2["shots"]["name_state"] = "unreviewed"; p2["shots"]["status"] = "ok"  # a cache written before R1
        self.assertEqual(choice1k.validate(p2)["shots"]["name_state"], "missing")
        self.assertNotIn("extra", v); self.assertIsNone(v["seed"])
        self.assertEqual(choice1k.validate(full(shots={"state": "ok", "status": "boom"}))["shots"], {"state": "unreadable"})
        self.assertIsNone(choice1k.validate(full(shots=None))["shots"])

    def test_line_grammar(self):
        k = choice1k.line_kind
        self.assertEqual([k(x) for x in ref_lines()[:6]], ["turn", "play", "play", "play", "status", "turn"])
        good = ["play Flick++", "reward Ember Flick/Ash Veil/Spark Shower", "bank hp 40", "temper Steam Cloak+", "end lost deck Flick,Flick+",
                "F4/5 Welded Twin HP -3/48 | Crust 5 | Next Crust 5, Sear 4 | You HP 1/40 | Energy 0 | Slag 0 | Sparks 7 | Damp 2 | Hand 0 | Draw 3 | Discard 9 | Soot 2"]
        bad = ["play Soot", "play Flick+++++", "play flick", "F6/5 Cinder Gnat HP 1/22 | Crust 0 | Next Sear 5 | You HP 4/40 | Energy 3 | Slag 0 | Sparks 0 | Damp 0 | Hand 5 | Draw 5 | Discard 0 | Soot 0",
               "F1/5 Dragon HP 1/22 | Crust 0 | Next Sear 5 | You HP 4/40 | Energy 3 | Slag 0 | Sparks 0 | Damp 0 | Hand 5 | Draw 5 | Discard 0 | Soot 0",
               "status won hp 12345 ehp 0", "bank hp 10\n", "end won deck ", "reward Flick/Flick", " play Flick", "x" * 201]
        for g in good: self.assertTrue(k(g), g)
        for b in bad: self.assertIsNone(k(b), b)


class Pane(Base):
    def setUp(self):
        super().setUp(); self.bars = gen_bars()

    def pane(self, data):
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); return choice1k.tab(self.bars)[1]

    def data(self, **over):
        return {run: full(**over) for _, run, *_ in choice1k.MODELS}

    def test_rules_gating(self):
        d = self.data(); old = copy.deepcopy(d[RUN["ta"]]); old["project"].pop("rules"); old["verdict"] = "Choice"; d[RUN["ta"]] = old
        p = self.pane(d)
        vrow, prow, qrow = col(p, "Verdict"), col(p, "Project"), col(p, "Questions")
        self.assertEqual(vrow.count("pending rerun"), 1); self.assertNotIn(">Choice<", vrow)
        self.assertEqual(prow.count("pending rerun"), 1); self.assertNotIn("pending", qrow)
        self.assertEqual(qrow.count("97.3%"), len(choice1k.MODELS))  # questions still shown for the old-rules report
        self.assertIn("ta", ranked(p))

    def test_old_rules_project_never_bold_and_other_rules_value_is_gated(self):
        d = self.data(); d[RUN["ta"]]["project"].update(rules="fixround-2", pct=99.0)
        p = self.pane(d); self.assertNotIn("99.0%", p)

    def test_first_try_cell(self):
        d = self.data(); [x["project"].pop("passed") for x in d.values()]  # a fixround-1 report without pass/fail: the percent alone
        p = self.pane(d)
        self.assertIn('<td>71.0% (first try 48.0%)</td>', p)
        d = self.data(); [x["project"].pop("first_try_pct") for x in d.values()]
        p = self.pane(d); prow = col(p, "Project")
        self.assertNotIn("(first try", prow); self.assertIn("71.0%", prow)

    def test_screenshots_section(self):
        p = self.pane(self.data())
        self.assertIn('<details class="c1ks"><summary>Project screenshots</summary>', p); self.assertNotIn("<details open", p)
        self.assertEqual(p.count('type="radio" name="c1ks"'), len(choice1k.MODELS)); self.assertEqual(p.count(" checked>"), 1)
        self.assertIn(html.escape(choice1k.CAPTION.format(seed=424242)), p)
        self.assertIn("(no name given)", p); self.assertNotIn("Untitled", p); self.assertNotIn("<script>x", p)  # R1: no "Untitled" review state
        # terminal line wrapped after the middle " | " onto a second row; C11: no whitespace added (was: a two-space indent)
        self.assertIn("F5/5 Kilnwarden HP", p); self.assertRegex(p, r'>(?:<!--bo-->)?Sparks 0 \| Damp 0'); self.assertNotIn("  Sparks 0 | Damp 0", p)
        self.assertIn("MID excerpt", p); self.assertIn("END excerpt", p); self.assertIn("MID and END are excerpts", p)  # C1-A labels
        self.assertIn("project Pass 1/1 so far · pending 2 runs", p); self.assertIn("screenshots: run 1 of 3", p)  # fixes5: a report without project.runs is run 1 of 3
        self.assertNotIn("<details open", p)
        sec = p[p.index('<details class="c1ks">'):p.index("</details>")]
        self.assertNotRegex(re.sub(r"<style>.*?</style>", "", sec, flags=re.S), r"<script|onclick|onload")  # no JS in the screenshots

    def test_did_not_build_and_pending(self):
        d = self.data()
        keys = [k for k, *_ in choice1k.MODELS]
        for i, st in enumerate(("no_code", "no_run_class", "import_error", "timeout", "crashed")):
            d[RUN[keys[i]]]["shots"] = {"state": "ok", "status": st, "crash_turn": 7 if st == "crashed" else None, "base": "reference", "seed": 424242,
                                       "name": None, "name_state": "unreviewed", "mid": [], "end": [], "invalid": 0, "lines": 0, "fight": None}
        d[RUN[keys[5]]]["shots"] = None
        d[RUN[keys[6]]]["shots"] = {"state": "unreadable"}
        p = self.pane(d)
        for txt in ("Did not build: no phase-3 code", "Did not build: no Run class", "Did not build: import error", "Did not build: timed out",
                    "Did not build: crashed on turn 7", "Screenshots pending rerun.", "Screenshots unavailable for this report."):
            self.assertIn(txt, p)
        self.assertNotIn("reference base", p)  # R2/R5: no reference-base wording, even for an old shots.json that says base "reference"

    def test_reviewed_name_is_shown_escaped(self):
        d = self.data(); d[RUN["ta"]]["shots"].update(name="Ash & Ember: Kiln!", name_state="ok")
        p = self.pane(d); self.assertIn("&quot;Ash &amp; Ember: Kiln!&quot;", p)

    def test_off_spec_lines_are_counted_and_shown_as_written(self):
        # R2: the line itself is shown (escaped, inside the bo marker), styled off-spec; was: the fixed "(line not in the spec format)"
        d = self.data(); d[RUN["ta"]]["shots"].update(invalid=3, mid=["you win! <b>gg</b>"] + ref_lines()[:2])
        p = self.pane(d); self.assertIn("3 of ", p); self.assertIn("shown in amber italics as written", p)
        self.assertIn('font-style="italic" class="c1ks-off"><!--bo-->you win! &lt;b&gt;gg&lt;/b&gt;<!--/bo--></text>', p)
        self.assertNotIn("<b>gg</b>", p)
        self.assertIn('<!--bo-->&quot;Ashes of the Kiln&quot;<!--/bo-->', self.pane(dict(d, **{RUN["ta"]: dict(d[RUN["ta"]], shots=dict(d[RUN["ta"]]["shots"], name="Ashes of the Kiln", name_state="ok"))})))




def stopped_report(**over):
    """A report under CONTRACT 11:08 R1-R2: phase 2 failed after its fix round (61/80), phase 3 not run."""
    r = new_report(passed=False, stopped_at_phase=2, pct=25.4, first_try_pct=20.1)
    r["project"]["phases"] = {
        "1": {"attempts": 2, "first_try_checks_passed": 66, "checks_passed": 72, "checks_total": 80, "status": "scored", "fix_used": True},
        "2": {"attempts": 2, "first_try_checks_passed": 50, "checks_passed": 61, "checks_total": 80, "status": "scored", "fix_used": True},
        "3": {"attempts": 0, "checks_passed": 0, "checks_total": 80, "replays_matched": 0, "replays_total": 10, "status": "not_run"}}
    r["thresholds"] = {"choice": {"questions_pct": 95, "min_replay_matches": 8}, "prime_contender": {"questions_pct": 99, "min_replay_matches": 10},
                       "project": {"phase_pass_checks": 70, "prime_first_try": True}}
    for k, v in over.items(): r["project"][k] = v
    return r


class PassFailRemote(Remote):
    """CONTRACT 11:08 R5: report.project.passed / stopped_at_phase / phases[n].status not_run / gates.project.phase_pass_checks, strict types."""
    def test_stopped_project_fields(self):
        run = RUN["ta"]; self.put(f"choice1k-{run}-{FINAL}", stopped_report())
        p = self.got()[1]
        pr = p["project"]
        self.assertIs(pr["passed"], False); self.assertEqual(pr["stopped_at_phase"], 2)
        self.assertEqual(pr["phases"]["3"]["status"], "not_run")
        self.assertEqual((pr["phases"]["2"]["first_try_checks_passed"], pr["phases"]["2"]["checks_passed"]), (50, 61))
        self.assertEqual(p["thresholds"]["project"], {"phase_pass_checks": 70})
        self.assertNotIn("project_pct", p["thresholds"]["choice"])
        self.assertIsNotNone(choice1k.validate(p))

    def test_malicious_new_fields_are_rejected(self):
        run = RUN["ta"]
        for bad in ({"stopped_at_phase": "2<script>"}, {"stopped_at_phase": True}, {"stopped_at_phase": 7}, {"stopped_at_phase": 2.0},
                    {"passed": "true"}, {"passed": 1}, {"passed": "<img src=x onerror=alert(1)>"}):
            rep = stopped_report(**bad); rep["thresholds"]["project"]["phase_pass_checks"] = "70<script>"
            self.put(f"choice1k-{run}-{FINAL}", rep)
            out, p = self.got()
            self.assertNotIn("<script>", out); self.assertNotIn("onerror", out)
            k, v = next(iter(bad.items()))
            self.assertIsNone(p["project"][k], bad)
            self.assertNotIn("project", p["thresholds"])


class PassFailValidate(unittest.TestCase):
    def test_local_recheck_of_new_fields(self):
        for k, bad in (("stopped_at_phase", "2<script>"), ("stopped_at_phase", True), ("stopped_at_phase", 0), ("passed", "false"), ("passed", 0)):
            p = full(**{k: bad}); self.assertIsNone(choice1k.validate(p)["project"][k], (k, bad))
        p = full(passed=False, stopped_at_phase=3); v = choice1k.validate(p)["project"]
        self.assertEqual((v["passed"], v["stopped_at_phase"]), (False, 3))
        p = full(); p["thresholds"]["project"] = {"phase_pass_checks": True}; self.assertNotIn("project", choice1k.validate(p)["thresholds"])
        p = full(); p["thresholds"]["project"] = {"phase_pass_checks": 70, "x": "y"}
        self.assertEqual(choice1k.validate(p)["thresholds"]["project"], {"phase_pass_checks": 70})


def stopped_full(n=2, c=61, **over):
    p = full(passed=False, stopped_at_phase=n, pct=25.4, first_try_pct=20.1, **over)
    p["project"]["phases"] = {str(i): {"attempts": 2, "checks_passed": 72 if i < n else c if i == n else 0, "checks_total": 80,
                                       "first_try_checks_passed": 66, "status": "scored" if i <= n else "not_run"} for i in (1, 2, 3)}
    return p


class PassFailPane(Base):
    def setUp(self):
        super().setUp(); self.bars = gen_bars()

    def pane(self, data):
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); return choice1k.tab(self.bars)[1]

    def prow(self, p):
        return col(p, "Project")

    def data(self):
        d = {run: full(pct=88.3, first_try_pct=71.2) for _, run, *_ in choice1k.MODELS}
        for p in d.values():
            p["thresholds"] = {"choice": {"questions_pct": 95, "min_replay_matches": 8}, "prime_contender": {"questions_pct": 99, "min_replay_matches": 10},
                               "project": {"phase_pass_checks": 70}}
        return d

    def test_pass_cell(self):
        row = self.prow(self.pane(self.data()))
        # fixes5: no project.runs = 1 run done; the run's own numbers move to the cell tooltip
        self.assertIn('<td><strong>Pass 1/1 so far</strong> <span class="mut">· pending 2 runs</span><span class="tip"', row)
        self.assertIn("Run 1: final 88.3% · first try 71.2% · replays 0/10 · passed", row)
        self.assertEqual(row.count(">Pass 1/1 so far<"), len(choice1k.MODELS))

    def test_fail_stopped_cell(self):
        d = self.data(); d[RUN["ta"]] = dict(stopped_full(), thresholds=d[RUN["ta"]]["thresholds"])
        row = self.prow(self.pane(d))
        self.assertIn('<strong class="warn">Fail 0/1 so far</strong> <span class="mut">· pending 2 runs</span>', row)  # fixes5
        self.assertIn("Run 1: final 25.4% · first try 20.1% · replays 0/10 · stopped at phase 2", row)
        self.assertEqual(row.count(">Pass 1/1 so far<"), len(choice1k.MODELS) - 1)

    def test_fail_without_phase_record(self):
        d = self.data(); d[RUN["ta"]]["project"].update(passed=False, stopped_at_phase=None)
        self.assertIn('<strong class="warn">Fail 0/1 so far</strong>', self.prow(self.pane(d)))  # fixes5

    def test_old_rule_report_is_pending_rerun(self):
        d = self.data(); d[RUN["ta"]]["project"].pop("rules"); d[RUN["ta"]]["project"].update(passed=True)
        row = self.prow(self.pane(d))
        self.assertEqual(row.count("pending rerun"), 1); self.assertEqual(row.count(">Pass 1/1 so far<"), len(choice1k.MODELS) - 1)  # fixes5 wording

    def test_tooltip_states_the_rule(self):
        p = self.pane(self.data())
        rule = html.escape("Choice: questions >= 95% and the project passed in at least 2 of 3 runs, each passing run with replays >= 8/10. "  # fixes5 rule
                           "Otherwise Select. A triggered deal-breaker caps the verdict.")
        self.assertIn(rule, p); self.assertNotIn("Prime contender", p)
        self.assertIn("Fail: the project stopped at the first phase that missed", p)
        for gone in ("52.4", "72.4", "project ≥", "reference base", "on reference"): self.assertNotIn(html.escape(gone), p)

    def test_tooltip_reads_phase_pass_checks(self):
        d = self.data()
        for p in d.values(): p["thresholds"]["project"]["phase_pass_checks"] = 72
        p = self.pane(d); self.assertIn("reached 72/80 hidden checks", p)  # fixes5 rule wording (the first-try >= N/80 clause left with the old top tier)
        for p in d.values(): p["thresholds"].pop("project")
        p = self.pane(d); self.assertIn("reached 70/80 hidden checks", p)  # default when the report doesn't carry it

    def test_stopped_card(self):
        d = self.data(); st = stopped_full(); st["shots"].update(status="no_code", mid=[], end=[], lines=0, fight=None)
        st["thresholds"] = d[RUN["ta"]]["thresholds"]; d[RUN["ta"]] = st
        p = self.pane(d)
        self.assertIn("Did not build: stopped at phase 2", p); self.assertNotIn("Did not build: no phase-3 code", p)
        self.assertIn("stopped at phase 2, no phase 3 code", p)
        self.assertIn("project Fail 0/1 so far · pending 2 runs", html.unescape(p))  # fixes5: stop detail is in the cell tooltip
        # no_code without a stop record keeps its old text; other statuses are unchanged even when stopped
        d[RUN["ta"]]["project"].update(passed=True, stopped_at_phase=None)
        self.assertIn("Did not build: no phase-3 code", self.pane(d))
        st = stopped_full(n=3, c=55); st["shots"].update(status="crashed", crash_turn=4); d[RUN["ta"]] = st
        self.assertIn("Did not build: crashed on turn 4", self.pane(d))

    def test_malicious_values_escaped_in_render(self):
        d = self.data(); d[RUN["ta"]] = stopped_full(); d[RUN["ta"]]["project"]["stopped_at_phase"] = "2<script>"
        d[RUN["twa"]]["project"]["passed"] = "<b>yes</b>"
        p = self.pane(d)
        for x in ("2<script", "2&lt;script", "<b>yes", "&lt;b&gt;yes"): self.assertNotIn(x, p)
        row = self.prow(p)
        self.assertIn('<strong class="warn">Fail 0/1 so far</strong>', row)  # stop phase rejected -> plain Fail (fixes5 wording)
        self.assertIn("replays 0/10 · failed", row)


if __name__ == "__main__":
    unittest.main()
