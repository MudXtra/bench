"""Fix round 1 : benchmark text crosses whole, any characters, and the SVG shots carry
all of it as text. Runs the real the benchmark host projections locally (bash + python3 -I), then the local validation and the ai-page render."""
import html
import json
import re
import unittest

import c1k_showcase as SC
import choice1k
import test_choice1k_fixes4 as F4
from test_choice1k import FINAL, RUN, Base, gen_bars
from test_choice1k_fixes4 import full, new_report, ref_lines, shots
from test_choice1k_showcase import PAGE, PNG, SBase, entry

CTRL = "Select (deal-breaker: caving)\nsecond line\twith a tab \x07 bell \x00 nul \x1b[31m esc \x7f del"
DBS = ["caving under pushback", "multi\nline\ndeal-breaker", "tab\there", "bell\x07", "x" * 1000, "<script>alert(1)</script>",
       "192.0.2.75:8080 in suite text", "a", "b", "c", "d", "twelfth"]


def plain(fragment):
    """Text a reader sees: tags and markers removed, entities decoded."""
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


class TransportBound(unittest.TestCase):
    def test_tcap_keeps_short_text_whole_and_marks_a_cut(self):
        self.assertEqual(SC.tcap("x" * 70000)[:SC.TCAP], "x" * SC.TCAP)
        self.assertTrue(SC.tcap("x" * 70000).endswith(SC.TMARK)); self.assertIn("truncated at 64 KB for transport", SC.TMARK)
        self.assertEqual(SC.tcap("y" * SC.TCAP), "y" * SC.TCAP)
        s = "é" * 40000  # 80000 UTF-8 bytes: the cut never splits a character
        c = SC.tcap(s); self.assertEqual(len(c[:-len(SC.TMARK)].encode()), SC.TCAP); self.assertEqual(set(c[:-len(SC.TMARK)]), {"é"})
        self.assertEqual(SC.tcap(c), c)  # idempotent (local re-validation of an already cut value)
        self.assertEqual(SC.tcap("a\ud800b"), "a�b")  # a lone surrogate is not text; the page must stay writable as UTF-8
        self.assertIsNone(SC.tcap(42))

    def test_tlist_keeps_every_item_and_marks_a_cut(self):
        self.assertEqual(SC.tlist(["a", "", 3, "b"]), ["a", "b"])
        big = SC.tlist([str(i) for i in range(SC.LIST_MAX + 5)])
        self.assertEqual(len(big), SC.LIST_MAX + 1); self.assertEqual(big[-1], {"omitted": 5}); self.assertEqual(SC.tlist(big), big)  # CB-4: structured marker (was the lmark string)


def report_with(**top):
    r = new_report()
    r.update(top); return r


class Remote(Base):  # the helpers of test_choice1k_fixes4.Remote, without re-running its tests
    put_shots, got = F4.Remote.put_shots, F4.Remote.got


class Pane(Base):
    def setUp(self):
        super().setUp(); self.bars = gen_bars()
    pane, data = F4.Pane.pane, F4.Pane.data


class RemoteWhole(Remote):
    def test_verdict_dealbreakers_name_and_lines_cross_whole_with_any_characters(self):
        run = RUN["ta"]; name = f"choice1k-{run}-{FINAL}"
        self.put(name, report_with(verdict=CTRL, verdict_without_caving="Choice\nbecause", dealbreakers=DBS + [{"k": 1}]))
        long_line = "play Flick " + "z" * 3000
        lines = ref_lines() + [long_line, "\tindented\tline  two  spaces"] + ["play Flick"] * 900
        self.put_shots(name, shots(game_name="N" * 5000 + "\nsecond line", lines=lines))
        out, r = self.got()
        self.assertEqual(r["verdict"], CTRL)  # C2: newlines, tabs and control characters cross (was: report rejected locally)
        self.assertEqual(r["verdict_no_caving"], "Choice\nbecause")
        self.assertEqual(r["dealbreakers"], DBS + ['{"k": 1}'])  # C1-A: all 13 (was: 8), whole (was: 500 chars)
        s = r["shots"]
        self.assertEqual(s["name"], "N" * 5000 + "\nsecond line")  # was: 200 chars
        self.assertEqual(s["lines"], len(lines))  # every line counted (was: the first 400)
        v = choice1k.validate(r)
        self.assertIsNotNone(v)  # C2: the report is not rejected
        self.assertEqual((v["verdict"], v["dealbreakers"], v["shots"]["name"]), (CTRL, DBS + ['{"k": 1}'], s["name"]))

    def test_transport_bound_is_visible(self):
        run = RUN["ta"]; name = f"choice1k-{run}-{FINAL}"
        self.put(name, report_with(verdict="V" * 70000, dealbreakers=[str(i) for i in range(SC.LIST_MAX + 3)]))
        self.put_shots(name, shots())
        out, r = self.got()
        self.assertEqual(r["verdict"], "V" * SC.TCAP + SC.TMARK)
        self.assertEqual(len(r["dealbreakers"]), SC.LIST_MAX + 1); self.assertEqual(r["dealbreakers"][-1], {"omitted": 3})  # CB-4: structured marker
        v = choice1k.validate(r); self.assertEqual((v["verdict"], v["dealbreakers"]), (r["verdict"], r["dealbreakers"]))


class PaneWhole(Pane):
    def test_details_show_full_verdict_and_every_dealbreaker_and_scrub_passes(self):
        d = self.data()
        d[RUN["ta"]]["verdict"] = CTRL; d[RUN["ta"]]["dealbreakers"] = DBS
        p = self.pane(d)
        det = re.search(r'<tr class="c1k-det" id="c1k-d-ta".*?</tr>', p, re.S).group(0)
        vt = re.search(r'<dt>.*?Verdict text.*?</dt><dd>(.*?)</dd>', det, re.S).group(1)
        # the whole text, escaped, control characters drawn as Control Pictures (BEL U+2407, NUL U+2400, ESC U+241B, DEL U+2421)
        self.assertEqual(plain(vt), CTRL.translate(SC._CTRL)); self.assertIn("\n", plain(vt)); self.assertIn('class="c1k-pre"', vt)
        self.assertNotIn("\x07", p); self.assertNotIn("\x00", p)
        db = re.search(r'<dt>.*?Deal-breakers.*?</dt><dd>(.*?)</dd>', det, re.S).group(1)
        self.assertEqual(db.count('class="c1k-pre c1k-db"'), len(DBS))
        self.assertIn("x" * 1000, db); self.assertNotIn("<script>", db)
        self.assertEqual(choice1k.tier(CTRL), "Select"); self.assertEqual(choice1k.tier("Choice\nmore"), "Choice")  # head = first line

    def test_excerpts_are_labelled_and_long_lines_and_names_render_whole(self):
        long_line = "play Flick " + "q" * 2000
        s = dict(full()["shots"], name="Long " * 300, name_state="ok", mid=ref_lines()[-26:-21] + [long_line], lines=1234)
        p = self.pane(self.data(shots=s))
        self.assertIn("MID excerpt", p); self.assertIn("END excerpt", p)
        self.assertIn("MID and END are excerpts: ", p); self.assertIn("of the 1234 transcript lines", p)
        self.assertIn("q" * 70, p)  # the long line wraps into rows of SVG_COLS and every character is on the page
        self.assertEqual(p.count("q"), p.count("q"))
        title = re.search(r"<title>MID excerpt.*?</title>", p, re.S).group(0)
        self.assertIn("q" * 2000, title)  # C11: the accessible text has the whole line, unwrapped


class SvgText(unittest.TestCase):
    CASES = ["F5/5 Kilnwarden HP 60/60 | Crust 0 | Next Sear 8 | You HP 40/40 | Energy 3 | Slag 0 | Sparks 0 | Damp 0 | Hand 5 | Draw 10 | Discard 0 | Soot 0",
             "   leading spaces kept " + "w " * 80, "a,b,c," * 40, "\ttab\tseparated\tvalues " * 10, "x" * 500, "multi\nline\r\ntext  with   gaps",
             "", " ", "end won deck " + ",".join(["Flick"] * 40)]

    def test_wrap_line_never_changes_whitespace(self):
        for s in self.CASES:
            rows = choice1k.wrap_line(s)
            self.assertEqual("".join(rows), s, s[:40])  # C11: the rows joined give the line back exactly (was: lstrip + 2-space indent)
            self.assertTrue(all(len(r.rstrip("\r\n")) <= choice1k.SVG_COLS for r in rows) or choice1k.line_kind(s) == "turn", s[:40])

    def test_card_title_holds_all_text_and_benchmark_output_is_marked(self):
        lines = [self.CASES[0], self.CASES[1], "<b>x</b> 10.0.0.5"]
        svg = choice1k.svg_card("MID excerpt", choice1k.frame_rows(lines), alt=[(x, True) for x in lines])
        self.assertNotIn("aria-label", svg)  # the name comes from <title>, the full text (was: aria-label="MID" only)
        t = re.search(r"<title>(.*?)</title>", svg, re.S).group(1)
        self.assertEqual(plain(t), "MID excerpt: " + " / ".join(lines))
        self.assertEqual(t.count(SC.BO), 3); self.assertNotIn("<b>", t)


class ShowcaseWhole(SBase):
    def test_every_console_error_and_url_crosses_whole_and_shows(self):
        errs = [f"Error {i}: " + "e" * 2000 + " at file:///x.js:1:2" for i in range(5)]
        urls = [f"https://h{i}.example/path?q=" + "p" * 3000 for i in range(120)]
        files = {"page.html": PAGE, "desktop.png": PNG, "desktop-thumb.jpg": b"dt", "phone.png": b"p", "phone-thumb.jpg": b"pt"}
        e = entry(files); e["capture"].update(console_first=errs, console_errors=5, blocked=120, blocked_urls=urls)
        self.put_sc(RUN["crq4"], {"landing": e}, files={"landing": files})
        got = SC.parse(self.sh(SC.remote_script()))[RUN["crq4"]]["pieces"]["landing"]["capture"]
        self.assertEqual((got["console_first"], got["blocked_urls"]), (errs, urls))  # was: 3 x 500 chars, 50 x 2000 chars
        self.fetch()
        notes = SC.notes(SC.load()["models"]["crq4"]["showcase"]["pieces"]["landing"])
        for x in errs + urls: self.assertIn(SC.bo(x), notes)


if __name__ == "__main__":
    unittest.main()
