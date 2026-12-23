"""Showcase tests : the benchmark host projection, file pull, cache, wrapper, Details block, and that the pane stays scrub-clean.
Run: python3 -B test_choice1k_showcase.py (from benchtab-showcase)."""
import base64
import hashlib
import html
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_choice1k import RUN, Base, gen_bars, run_rows
from test_choice1k_fixes5 import proj5, THREE
import c1k_showcase as SC
import choice1k

PAGE = b"<!DOCTYPE html><html><body><h1>Tidewater</h1><script>fetch('https://evil.example.com/x')</script></body></html>"
PNG = b"\x89PNG fake desktop"
sha = lambda b: hashlib.sha256(b).hexdigest()


def text_json(text="Tidewater", attrs=(), truncated=False, views=("desktop", "phone")):
    """A capture-0.3 text.json (rendered text)."""
    return json.dumps({"schema": "choice1k-showcase-text-1", "capture_version": "0.3", "piece": "landing",
                       "views": {v: {"frames": [{"title": "T", "text": text, "attrs": list(attrs)}], "truncated": truncated} for v in views}}).encode()


TEXT = text_json()


def entry(files, **over):
    e = {"status": "ok", "reason": None, "gen": {"gen_s": 192.4, "completion_tokens": 18204, "reasoning_tokens": 9800, "recovery_used": False},
         "html_bytes": len(PAGE),
         "capture": {"state": "ok", "rendered": True, "console_errors": 2,
                     "console_first": ["TypeError: x is not a function at file:///in/landing/page.html:12:5", "mock5 said hi", "ok error"],
                     "blocked": 2, "blocked_urls": ["https://fonts.googleapis.com/css?x", "http://192.0.2.75:8080/a"],
                     "page_height": {"desktop": 3000, "phone": 9000}, "height_capped": {"desktop": False, "phone": True}, "tool": {"x": "y"}},
         "files": {n: {"sha256": sha(b), "bytes": len(b)} for n, b in files.items()}}
    e.update(over)
    return e


class SBase(Base):
    def setUp(self):
        super().setUp()
        t = Path(self.tmp.name)
        for name, val in (("STATE", t / "state" / "choice1k-showcase.json"), ("CACHE", t / "state" / "choice1k-showcase")):
            p = patch.object(SC, name, val); p.start(); self.addCleanup(p.stop)
        # R4 (no-filter, 2026-12-11): choice1k.sc_reviewed is gone, so no review patch is needed; the overlay/scan report live in tmp
        for name, val in (("SCAN_REPORT", t / "state" / "bench-scan-report.json"), ("OVERLAY", t / "state" / "bench-overlay.json")):
            p = patch.object(SC, name, val); p.start(); self.addCleanup(p.stop)
        self.bars = gen_bars()

    def put_sc(self, run, pieces, tag="", files=None, at="2026-12-10T10:00:00Z"):
        d = self.reports / f"choice1k-{run}{('-' + tag) if tag else ''}" / "showcase"
        for p, fs in (files or {}).items():
            (d / p).mkdir(parents=True, exist_ok=True)
            for n, b in fs.items(): (d / p / n).write_bytes(b)
        d.mkdir(parents=True, exist_ok=True)
        (d / "showcase.json").write_text(json.dumps({"schema": "choice1k-showcase-1", "generated_at": at, "pieces": pieces}))
        return d

    def sh(self, script):
        r = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def fetch(self):
        return SC.fetch(runner=lambda: self.sh(SC.remote_script()), files_runner=lambda w: self.sh(SC.files_script(w)))

    def standard(self):
        files = {"page.html": PAGE, "desktop.png": PNG, "phone.png": b"phone", "desktop-thumb.jpg": b"dt", "phone-thumb.jpg": b"pt"}
        dfiles = dict(files, **{"clip.mp4": b"mp4", "poster.jpg": b"poster"})
        # text.json is written by capture 0.3 next to the other files but NOT listed in showcase.json (summarize does not know it)
        self.put_sc(RUN["qwen4q8"], {"landing": entry(files), "dashboard": entry(dfiles)},
                    files={"landing": dict(files, **{"text.json": TEXT}), "dashboard": dict(dfiles, **{"text.json": TEXT})})

    def one(self, page, text=TEXT, key="crq4"):
        """One landing piece for model key with this page and (optional) text.json; returns its Details row after a fetch."""
        files = {"page.html": page, "desktop.png": PNG, "desktop-thumb.jpg": b"dt", "phone.png": b"p", "phone-thumb.jpg": b"pt"}
        disk = dict(files, **({"text.json": text} if text is not None else {}))
        self.put_sc(RUN[key], {"landing": entry(files)}, files={"landing": disk})
        self.fetch()


class Projection(SBase):
    def test_only_allowed_fields_leave_the_box_and_benchmark_text_is_kept(self):
        self.standard()
        got = SC.parse(self.sh(SC.remote_script()))
        e = got[RUN["qwen4q8"]]["pieces"]["landing"]
        self.assertEqual(got[RUN["qwen"]], None)
        self.assertNotIn("tool", e["capture"]); self.assertNotIn("page_height", e["capture"])
        # R7: full blocked URLs as written (was: host names only, max 5). R6: console text as written (was: URLs/paths/colons stripped).
        self.assertNotIn("blocked_hosts", e["capture"])
        self.assertEqual(e["capture"]["blocked_urls"], ["https://fonts.googleapis.com/css?x", "http://192.0.2.75:8080/a"])
        self.assertEqual(e["capture"]["console_first"], ["TypeError: x is not a function at file:///in/landing/page.html:12:5", "mock5 said hi", "ok error"])
        self.assertEqual(set(e["files"]), {"page.html", "desktop.png", "phone.png", "desktop-thumb.jpg", "phone-thumb.jpg", "text.json"})
        self.assertEqual(e["files"]["text.json"], {"sha256": sha(TEXT), "bytes": len(TEXT)})  # hashed on the box, not taken from showcase.json

    def test_sha_mismatch_symlink_and_unknown_names_are_dropped(self):
        files = {"page.html": PAGE, "desktop.png": PNG}
        e = entry(files); e["files"]["desktop.png"]["sha256"] = "0" * 64; e["files"]["evil.sh"] = {"sha256": sha(b"x"), "bytes": 1}
        d = self.put_sc(RUN["qwen4q8"], {"landing": e}, files={"landing": dict(files, **{"evil.sh": b"x"})})
        os.unlink(d / "landing" / "page.html"); os.symlink("/etc/hostname", d / "landing" / "page.html")
        got = SC.parse(self.sh(SC.remote_script()))[RUN["qwen4q8"]]["pieces"]["landing"]
        self.assertEqual(got["files"], {})
        self.assertEqual(SC.parse(self.sh(SC.remote_script()))[RUN["qwen4q8"]]["pieces"]["dashboard"], {"status": "not_run"})

    def test_newest_showcase_among_run_and_rescore_dirs_wins(self):
        self.put_sc(RUN["qwen4q8"], {"landing": {"status": "no_output", "reason": "cut_off", "gen": {}}}, at="2026-12-10T09:00:00Z")
        self.put_sc(RUN["qwen4q8"], {"landing": {"status": "no_output", "reason": "no_html", "gen": {}}}, tag="rescore-proj2-20261208", at="2026-12-10T11:00:00Z")
        got = SC.parse(self.sh(SC.remote_script()))[RUN["qwen4q8"]]
        self.assertEqual((got["tag"], got["pieces"]["landing"]["reason"]), ("rescore-proj2-20261208", "no_html"))

    def test_local_validation_rejects_bad_shapes(self):
        self.assertIsNone(SC.validate({"generated_at": "x", "tag": "original"}))
        self.assertIsNone(SC.validate({"generated_at": "2026-12-10T10:00:00Z", "tag": "../x"}))
        v = SC.validate({"generated_at": "2026-12-10T10:00:00Z", "tag": "original", "pieces": {"landing": {"status": "ok", "files": {
            "page.html": {"sha256": "A" * 64, "bytes": 3}, "desktop.png": {"sha256": "a" * 64, "bytes": 10**9}},
            "capture": {"console_first": ["has:colon", "fine"], "blocked_hosts": ["Evil Host", "ok.example.com"]}}}})
        p = v["pieces"]["landing"]
        # R6/R7: text is no longer cleaned; a pre-R7 cache's blocked_hosts is read as blocked_urls until the next fetch
        self.assertEqual(p["files"], {}); self.assertEqual(p["capture"]["console_first"], ["has:colon", "fine"])
        self.assertEqual(p["capture"]["blocked_urls"], ["Evil Host", "ok.example.com"])
        long = SC.validate({"generated_at": "2026-12-10T10:00:00Z", "tag": "original", "pieces": {"landing": {"status": "ok",
            "capture": {"console_first": ["e" * 900], "blocked_urls": [f"https://h{i}.example/" + "p" * 3000 for i in range(80)]}}}})
        c = long["pieces"]["landing"]["capture"]
        # C1-A (fix round 1): whole text and every URL (was: 500 chars, 50 URLs of 2000 chars)
        self.assertEqual(c["console_first"], ["e" * 900]); self.assertEqual(len(c["blocked_urls"]), 80)
        self.assertTrue(all(u.endswith("p" * 3000) for u in c["blocked_urls"]))
        self.assertEqual(v["pieces"]["dashboard"], {"status": "not_run"})


class Fetch(SBase):
    def test_fetch_pulls_and_verifies_files_then_nothing_on_the_next_run(self):
        self.standard()
        self.assertTrue(self.fetch())
        for b, n in ((PAGE, "page.html"), (PNG, "desktop.png"), (b"mp4", "clip.mp4")):
            self.assertEqual(SC.cached(sha(b), n).read_bytes(), b)
        calls = []
        SC.fetch(runner=lambda: self.sh(SC.remote_script()), files_runner=lambda w: calls.append(w) or "")
        self.assertEqual(calls, [])

    def test_a_forged_file_is_not_cached(self):
        self.standard()
        forged = lambda w: "\n".join(f"C1KSF {x[4]} {base64.b64encode(b'forged').decode()}" for x in w)
        self.assertFalse(SC.fetch(runner=lambda: self.sh(SC.remote_script()), files_runner=forged))
        self.assertIsNone(SC.cached(sha(PAGE), "page.html"))

    def test_failed_read_keeps_the_last_good_data(self):
        self.standard(); self.assertTrue(self.fetch())
        before = SC.load()["models"]
        self.assertFalse(SC.fetch(runner=lambda: "boom", files_runner=lambda w: ""))
        self.assertEqual(SC.load()["models"], before)

    def test_entry_for_another_run_is_dropped(self):
        self.standard(); self.fetch()
        d = json.loads(SC.STATE.read_text()); d["models"]["qwen4q8"]["run"] = "other-run"; SC.STATE.write_text(json.dumps(d))
        self.assertEqual(SC.load()["models"], {})


class Render(SBase):
    def pane(self):
        choice1k.fetch(runner=lambda: "C1K " + json.dumps({run: proj5(THREE()) for _, run, *_ in choice1k.MODELS}))
        return choice1k.tab(self.bars)[1]

    def detail(self, pane, key):
        return re.search(rf'<tr class="c1k-det" id="c1k-d-{key}".*?</tr>', pane, re.S).group(0)

    def test_every_row_has_a_showcase_block(self):
        self.standard(); self.fetch(); pane = self.pane()
        for key, *_ in choice1k.MODELS:
            d = self.detail(pane, key)
            self.assertIn('<div class="c1k-sc"><h4>Showcase', d)
            if key != "qwen4q8": self.assertIn("not run yet", d)
        d = self.detail(pane, "qwen4q8")
        self.assertEqual(d.count("<figure"), 2)
        self.assertEqual(d.count('<a class="c1k-live"'), 0)  # S1 (fix round 2): no "View page" link (was: 2)
        self.assertEqual(d.count("<video"), 1)
        self.assertIn('preload="none"', d); self.assertIn('loading="lazy"', d)
        for u in re.findall(r'(?:src|href|poster)="([^"]+)"', d):
            self.assertRegex(u, r"^c1k-showcase/[0-9a-f]{64}\.(?:png|jpg|mp4)$")  # S1: never .html

    def test_notes_show_console_text_and_blocked_urls_as_written_inside_markers(self):
        self.standard(); self.fetch(); d = self.detail(self.pane(), "qwen4q8")
        self.assertIn("rendered · 2 console errors · 2 outside requests blocked", d)
        self.assertIn("built in 3 min 12 s · 18,204 tokens (9,800 thinking)", d)
        self.assertIn("page taller than the screenshot cap", d)
        # R6/R7/R9: benchmark output shown as written, escaped, inside <!--bo--> markers (was: cleaned, hosts only, private host examples dropped)
        self.assertIn("<code><!--bo-->TypeError: x is not a function at file:///in/landing/page.html:12:5<!--/bo--></code>", d)
        self.assertIn("<code><!--bo-->mock5 said hi<!--/bo--></code>", d)
        self.assertIn("<code><!--bo-->http://192.0.2.75:8080/a<!--/bo--></code>", d)
        self.assertIn("<code><!--bo-->https://fonts.googleapis.com/css?x<!--/bo--></code>", d)

    def test_no_output_and_unfinished_are_shown(self):
        self.put_sc(RUN["hy4"], {"landing": {"status": "no_output", "reason": "cut_off", "gen": {"gen_s": 600.0, "completion_tokens": 65536}},
                                 "dashboard": {"status": "unfinished", "gen": {}}})
        self.fetch(); d = self.detail(self.pane(), "hy4")
        self.assertIn("no output: cut off at the length limit", d); self.assertIn("65,536 tokens", d); self.assertIn("not finished yet", d)

    # R5 (no-filter, owner request): the asset scan only reports. Every former "held" case is now published and listed in
    # state/bench-scan-report.json (was: "held for review", nothing published).
    def test_a_page_with_an_internal_name_is_published_and_reported(self):
        self.one(b"<html><body>served from mock5</body></html>"); d = self.detail(self.pane(), "crq4")
        self.assertNotIn("held for review", d); self.assertNotIn("awaiting review", d); self.assertIn("c1k-showcase/", d)
        out = Path(self.tmp.name) / "site"
        self.assertTrue(SC.publish_assets(out))
        lines = SC.scan_report()
        self.assertTrue(any("crq4/landing: page internal name" in l for l in lines), lines)
        rep = json.loads(SC.SCAN_REPORT.read_text())
        self.assertEqual(rep["schema"], "bench-scan-report-1")
        hit = [h for h in rep["hits"] if h["key"] == "crq4" and h["where"] == "page"]
        self.assertEqual(hit[0]["hit"], "internal name"); self.assertIn("mock5", hit[0]["context"])

    def published(self, page, text=TEXT):
        self.one(page, text); d = self.detail(self.pane(), "crq4")
        return ("held for review" not in d and "awaiting review" not in d and "c1k-showcase/" in d
                and SC.publish_assets(Path(self.tmp.name) / "site") != [])

    def reported(self, what):
        return any(what in l for l in SC.scan_report())

    def test_clean_page_with_clean_rendered_text_is_published(self):
        self.assertTrue(self.published(b"<html><body><h1>Tidewater</h1></body></html>"))
        self.assertEqual(SC.scan_report(), [])

    def test_entity_and_escape_encoded_names_are_published_and_reported(self):
        for page in (b"<p>served by mo&#99;k5</p>", b"<p>&#x2F;srv&#x2F;stacks</p>", b"<p>mo&amp;#99;k5</p>",
                     b"<script>t='\\x6dock5'</script>", b"<script>t='\\u006dock5'</script>", b"<a href='%2Fsrv%2Fdata'>x</a>",
                     b"<script>t='mo' + 'ck5'</script>", b"<script>t=String.fromCharCode(109,111,99,107,53)</script>"):
            with self.subTest(page=page):
                self.assertTrue(SC.asset_problems(page.decode()), page)  # the scan still sees it ...
                self.assertTrue(self.published(page))                    # ... but the piece is shown
                self.assertTrue(self.reported("crq4/landing: page "))

    def test_atob_payload_is_found_by_the_static_decode_and_reported(self):
        page = b"<script>document.body.textContent = atob('" + base64.b64encode(b"served by mock5") + b"')</script>"
        self.assertIn("internal name", SC.asset_problems(page.decode()))
        self.assertTrue(self.published(page)); self.assertTrue(self.reported("page internal name"))

    def test_script_computed_text_is_found_by_the_rendered_text_scan_and_reported(self):
        # the raw page gives the static screen nothing; only the rendered text (what a browser shows) has the name
        page = b"<script>document.write([108,110,98,106,52].map(c => String.fromCodePoint(c + 1)).join(''))</script>"
        self.assertEqual(SC.asset_problems(page.decode()), [])
        self.assertEqual(SC.page_problems(page.decode(), text_json("hello mock5")), ["rendered: internal name"])
        self.assertTrue(self.published(page, text_json("hello mock5"))); self.assertTrue(self.reported("rendered internal name"))
        self.assertEqual(SC.page_problems(page.decode(), text_json("ok", attrs=["/home/someone/x"])), ["rendered: internal path"])
        self.assertEqual(SC.page_problems(page.decode(), text_json("token " + base64.b64encode(b"served by mock5").decode())),
                         ["rendered: internal name"])

    def test_missing_truncated_or_partial_rendered_text_is_reported_not_held(self):
        clean = b"<html><body><h1>Tidewater</h1></body></html>"
        for text in (None, b"not json", text_json(truncated=True), text_json(views=("desktop",)),
                     json.dumps({"schema": "choice1k-showcase-text-1", "views": {"desktop": {"frames": [], "truncated": False},
                                                                                  "phone": {"frames": [], "truncated": False}}}).encode()):
            with self.subTest(text=text):
                self.assertIn("rendered text missing or incomplete", SC.page_problems(clean.decode(), text))
        self.assertTrue(self.published(clean, None)); self.assertTrue(self.reported("rendered text missing or incomplete"))

    def test_pending_fetch_is_transient_never_a_review_state(self):
        self.one(b"<html><body>x</body></html>")
        for f in SC.CACHE.glob("*.png"): f.unlink()  # a screenshot listed but not cached (S1: page.html is scan-only, never pending UI)
        d = self.detail(self.pane(), "crq4")
        self.assertIn("pending fetch", d); self.assertNotRegex(d, r"(?i)review|held")

    def test_warning_puts_the_piece_in_a_details_and_keeps_everything(self):
        self.standard(); self.fetch()
        SC.OVERLAY.parent.mkdir(parents=True, exist_ok=True)
        SC.OVERLAY.write_text(json.dumps({"warnings": {"qwen4q8": {"landing": "Flashing images"}, "nope": "x"}}))
        d = self.detail(self.pane(), "qwen4q8")
        m = re.search(r'<details class="c1k-warn"><summary>Content warning: Flashing images — show</summary>(.*?)</details>', d, re.S)
        self.assertTrue(m, d[:400])
        self.assertIn("<img", m.group(1)); self.assertIn("First console errors", m.group(1))  # everything is inside, nothing removed
        self.assertEqual(d.count("<details"), 1)  # the dashboard piece is not warned

    def test_whole_pane_keeps_the_row_rules(self):
        self.standard(); self.fetch(); pane = self.pane()
        self.assertNotIn("eligible", re.sub(r"<!--.*?-->", "", pane).lower())
        for key, rank, cells in run_rows(pane):
            eng, ver = choice1k.INFO[key][1:3]
            self.assertIn(html.escape(eng + " " + ver), cells[choice1k.COLUMNS.index("Engine/Version")])
            self.assertIn(html.escape(choice1k.INFO[key][3]), cells[choice1k.COLUMNS.index("Quant")])
        for must in ('id="choice-filter"', 'class="c1k-seg"', "position:sticky;left:0"):
            self.assertIn(must, pane)

    def test_publish_assets_writes_content_addressed_files_only(self):
        # S1 : no view wrapper any more (was: one sandboxed wrapper per page, and an escaping test)
        self.standard(); self.fetch()
        out = Path(self.tmp.name) / "site"
        names = SC.publish_assets(out)
        self.assertTrue(names); self.assertTrue(all(re.fullmatch(r"[0-9a-f]{64}\.(png|jpg|mp4)", n) for n in names))
        self.assertNotIn(f"{sha(PAGE)}.html", names)  # the raw model page is never published
        self.assertNotIn(f"{sha(TEXT)}.json", names)  # nor the rendered text
        self.assertEqual(SC.publish_assets(out), names)  # idempotent


if __name__ == "__main__":
    unittest.main()
