"""Rows layout tests (owner request): one row per build, grouped by base model (default) or engine, with a toggle.
Run: python3 -B test_choice1k_rows.py (from benchtab-rows)."""
import copy
import html
import json
import re
import unittest

from test_choice1k import RUN, Base, gen_bars, run_rows, col, ranked
from test_choice1k_fixes5 import proj5, THREE, ONE
import choice1k

GROUP = re.compile(r'<tbody class="c1k-g" data-mode="(\w+)" data-g="([a-z0-9-]+)"( hidden)?>(.*?)</tbody>', re.S)
HEAD = re.compile(r'<button type="button" class="c1k-gt" aria-expanded="true" disabled>(.*?)</button>', re.S)

def plain(s): return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r'<span class="tip".*?</span></span>', "", s, flags=re.S))).strip()

def groups(pane, mode):
    """[(slug, hidden, heading text, [row keys in page order])] for one mode."""
    out = []
    for m, g, hid, body in GROUP.findall(pane):
        if m == mode:
            out.append((g, bool(hid), plain(HEAD.search(body).group(1)), re.findall(r'<tr class="c1k-run" data-k="([a-z0-9]+)"', body)))
    return out


class Data(unittest.TestCase):
    def test_every_build_has_a_base_model_and_engine(self):
        keys = [m[0] for m in choice1k.MODELS]
        self.assertEqual(set(keys) - set(choice1k.BASE), set(), "a new build needs a BASE entry")
        self.assertEqual(set(keys) - set(choice1k.INFO), set(), "a new build needs an INFO entry (engine, version, quant)")
        self.assertEqual(set(choice1k.BASE) - set(keys), set())
        by = {}
        for k in keys: by.setdefault(choice1k.BASE[k], set()).add(k)
        self.assertEqual(by, {"Qwen3.8 Flash-Next": {"qwen", "stockqwen", "crfn"},
                              "Qwen4 35B-A3B": {"qwen4q8", "qwen4q4", "qwen4ht4", "qwen4abl", "crq4", "ciru", "qwen4unx", "qwen4unpi", "qwen4gsq"},
                              "Flint 40B-A2.5B": {"stock", "flint11", "uncut", "ta", "twa"}, "Hy4-flash": {"hy4"}, "GLM 5.3 Flash": {"glm53"}})
        self.assertEqual({choice1k.engine_of(k) for k in keys}, {"Halogen", "Gufo", "llama.cpp", "Crucible", "Kyojin", "Loom"})

    def test_unknown_build_groups_under_other(self):
        self.assertEqual(choice1k.base_of("nope"), choice1k.OTHER); self.assertEqual(choice1k.engine_of("nope"), choice1k.OTHER)

    def test_model_count_words(self):
        for n in range(2, 16): self.assertIn(n, choice1k.NUMBER_WORDS)
        self.assertEqual(choice1k.NUMBER_WORDS[15], "fifteen")


class Rows(Base):
    def setUp(self):
        super().setUp(); self.bars = gen_bars()

    def pane(self, data):
        choice1k.fetch(runner=lambda: "C1K " + json.dumps(data)); return choice1k.tab(self.bars)[1]

    def mixed(self):
        """Choice for every Qwen4 build and hy4 (questions vary), Select for the rest, one pending Flint build."""
        d = {run: proj5(THREE(), verdict="Select (project passed 1 of 3 runs)") for _, run, *_ in choice1k.MODELS}
        for x in d.values(): x["questions"]["pct"] = 80.0
        for k, q in (("crq4", 97.3), ("qwen4q8", 96.0), ("qwen4q4", 95.5), ("hy4", 96.5)):
            d[RUN[k]] = proj5(THREE(), verdict="Choice"); d[RUN[k]]["questions"]["pct"] = q
        for k, q in (("qwen", 90.0), ("stock", 92.0), ("flint11", 70.0)): d[RUN[k]]["questions"]["pct"] = q
        d[RUN["uncut"]] = proj5(ONE(), verdict="Pending: 1 of 3 project runs done (no verdict)")
        d[RUN["uncut"]]["questions"]["pct"] = 85.0
        for x in d.values(): x["sections"]["tools"].update(pct=95.0, status="scored")  # comparable, so best-value bolding applies
        return d

    def test_one_row_per_build_with_the_columns(self):
        p = self.pane(self.mixed()); rows = run_rows(p)
        self.assertEqual(sorted(k for k, _, _ in rows), sorted(m[0] for m in choice1k.MODELS))
        self.assertTrue(all(len(c) == len(choice1k.COLUMNS) for _, _, c in rows))
        thead = p[p.index("<thead>"):p.index("</thead>")]
        self.assertEqual([plain(x) for x in re.findall(r'<th scope="col">(.*?)</th>', thead, re.S)], list(choice1k.COLUMNS))
        self.assertEqual(p.count('<tr class="c1k-det"'), len(choice1k.MODELS))

    def test_every_row_shows_engine_version_and_quant(self):
        p = self.pane(self.mixed())
        for k, _, cells in run_rows(p):
            _, eng, ver, qnt = choice1k.INFO[k]
            self.assertEqual(plain(cells[1]), f"{eng} {ver}", k); self.assertEqual(plain(cells[2]), qnt, k)  # full version, not the group name

    def test_groups_by_model_sorted_by_best_build(self):
        p = self.pane(self.mixed()); g = groups(p, "model"); rk = {k: i for i, k in enumerate(ranked(p))}
        self.assertEqual([x[0] for x in g], ["qwen4-35b-a3b", "hy4-flash", "flint-40b-a2-5b", "qwen3-8-flash-next", "glm-5-3-flash"])
        self.assertTrue(all(not hid for _, hid, _, _ in g))                                       # no-JS default: By model, all shown
        self.assertEqual(g[0][3][:3], ["crq4", "qwen4q8", "qwen4q4"])     # Choice by questions first
        for _, _, _, keys in g: self.assertEqual([rk[k] for k in keys], sorted(rk[k] for k in keys))  # rows sorted inside the group
        self.assertEqual(g[0][2], "Qwen4 35B-A3B · 9 builds · best: Choice 97.3% (EXL3, Crucible)")
        self.assertEqual(g[1][2], "Hy4-flash · 1 build · best: Choice 96.5% (IQ3_XXS, llama.cpp)")
        self.assertEqual(g[2][3][-1], "uncut")                                                      # pending sorts after every tier
        self.assertEqual(sum(len(x[3]) for x in g), len(choice1k.MODELS))

    def test_engine_groups_are_rendered_hidden_and_empty(self):
        p = self.pane(self.mixed()); g = groups(p, "engine")
        self.assertEqual([x[0] for x in g], ["crucible", "llama-cpp", "gufo", "halogen", "kyojin", "loom"])
        self.assertTrue(all(hid and not keys for _, hid, _, keys in g))                            # JS moves the rows in; no duplicates
        self.assertEqual(g[0][2], "Crucible · 2 builds · best: Choice 97.3% (Qwen4 35B EXL3 (Crucible))")
        self.assertEqual(g[3][2].split(" · ")[:2], ["Halogen", "9 builds"])
        for k, _, _ in run_rows(p):                                                                  # every row names its target groups
            row = re.search(rf'<tr class="c1k-run" data-k="{k}"[^>]*>', p).group(0)
            self.assertIn(f'data-model="{choice1k.slug(choice1k.BASE[k])}"', row); self.assertIn(f'data-engine="{choice1k.slug(choice1k.INFO[k][1])}"', row)

    def test_toggle_markup(self):
        p = self.pane(self.mixed())
        seg = re.search(r'<div class="c1k-seg" role="group" aria-label="Group builds" hidden>(.*?)</div>', p, re.S)
        self.assertTrue(seg, "toggle is a labelled group, hidden until JS runs")
        self.assertEqual(re.findall(r'<button type="button" data-mode="(\w+)" aria-pressed="(\w+)">([^<]+)</button>', seg.group(1)),
                         [("model", "true", "By model"), ("engine", "false", "By engine")])
        self.assertEqual(p.count('class="c1k-gt" aria-expanded="true" disabled>'), 11)               # group headings: inert without JS
        self.assertEqual(p.count('class="c1k-more" aria-expanded="false" aria-controls="c1k-d-'), len(choice1k.MODELS))
        self.assertEqual(p.count('aria-controls="c1k-d-'), p.count('<tr class="c1k-det" id="c1k-d-'))
        markup = re.sub(r"<(style|script)>.*?</\1>", "", p, flags=re.S)
        self.assertNotIn("c1k-closed", markup); self.assertNotIn("c1k-shut", markup); self.assertNotIn("c1k-out", markup)  # no-JS: all open
        js = choice1k.ROWS_JS
        for x in ("localStorage.getItem('c1k-group')", "localStorage.setItem('c1k-group'", "aria-pressed", "aria-expanded", "b.disabled=false", "seg.hidden=false"):
            self.assertIn(x, js)
        self.assertNotIn("innerHTML", js); self.assertNotIn("eval(", js)

    def test_filter_script_hides_rows_and_empty_groups(self):
        js = choice1k.ROWS_JS
        self.assertIn("r.classList.toggle('c1k-out',!show)", js)                                    # rows (and their detail rows) filter
        self.assertIn("g.hidden=g.dataset.mode!==mode||!g.querySelector('tr.c1k-run:not(.c1k-out)')", js)  # a group with no match hides
        self.assertIn("tooluseweightedits", js)                                                      # the toollora alias stays
        p = self.pane(self.mixed())
        self.assertIn('<input id="choice-filter" type="search"', p); self.assertIn('aria-controls="choice-results"', p)
        self.assertIn('role="status" aria-live="polite"', p)
        self.assertIn("tr.c1k-out", choice1k.ROWS_CSS)

    def test_detail_row_holds_sections_replays_cold_and_runs(self):
        p = self.pane(self.mixed())
        det = re.search(r'<tr class="c1k-det" id="c1k-d-crq4".*?</tr>', p, re.S).group(0); t = plain(det)
        for w in ("Code", "Forms", "Plans", "Rules", "Tools", "Replays", "Cold start", "Project runs", "Run 1: final", "About"):
            self.assertIn(w, t)
        for gone in ("Code", "Replays", "Cold start"): self.assertNotIn(gone, [plain(c) for c in re.findall(r'<th scope="col">(.*?)</th>', p, re.S)])

    def test_without_caving_only_in_the_changed_builds_detail(self):
        d = self.mixed(); d[RUN["ta"]]["verdict"] = "Select (deal-breaker: caving under pushback)"; d[RUN["ta"]]["verdict_no_caving"] = "Choice"
        p = self.pane(d)
        self.assertEqual(p.count("Verdict if caving were not a deal-breaker"), 1)
        self.assertIn("Verdict if caving", re.search(r'<tr class="c1k-det" id="c1k-d-ta".*?</tr>', p, re.S).group(0))

    def test_best_value_bold_across_all_builds(self):
        p = self.pane(self.mixed())
        self.assertEqual(col(p, "Questions").count("<strong>"), 1); self.assertIn("<strong>97.3%</strong>", col(p, "Questions"))

    def test_no_eligible_or_prime_wording_anywhere(self):
        d = self.mixed(); d[RUN["hy4"]]["verdict"] = "Prime contender"
        p = self.pane(d)
        # R3/R9 (no-filter, 2026-12-11): the suite's own verdict text is shown as written inside <!--bo--> markers (here "Prime
        # contender", in the Details "Verdict text" row). Our own wording (everything outside the markers) still never says it.
        own = html.unescape(re.sub(r"<!--bo-->.*?<!--/bo-->", "", p, flags=re.S))
        self.assertNotIn("eligible", own.lower()); self.assertNotIn("prime", own.lower())
        self.assertIn("<!--bo-->Prime contender<!--/bo-->", p)
        self.assertNotIn(choice1k.NOTE_MARK, p)
        self.assertEqual(set(plain(c) for c in re.findall(r"<td>.*?</td>", col(p, "Verdict"), re.S)) - {"Choice", "Select", "pending 2 runs"}, set())


    def test_heading_counts_models(self):
        p = self.pane(self.mixed())
        self.assertIn(choice1k.NUMBER_WORDS[len(choice1k.MODELS)].capitalize() + " models. Same test.", p)


if __name__ == "__main__":
    unittest.main()
