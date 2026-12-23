"""Fix round 2 . Each test fails on the round-1 code (W/tmp/pre-fix2)."""
import copy
import html
import json
import re
import unittest

import c1k_showcase as SC
import choice1k
import test_choice1k_fixes4 as F4
from test_choice1k import RUN, Base, gen_bars
from test_choice1k_fixes5 import THREE, proj5


def plain(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


class Pane(Base):
    def setUp(self):
        super().setUp(); self.bars = gen_bars()
    pane, data = F4.Pane.pane, F4.Pane.data

    def without_caving(self, d, key="ta"):
        det = re.search(rf'<tr class="c1k-det" id="c1k-d-{key}".*?</tr>', self.pane(d), re.S).group(0)
        m = re.search(r'<dt>.*?Without caving.*?</dt><dd>(.*?)</dd>', det, re.S)
        return m.group(1) if m else None


# ---------- CB-1 (C1): verdict_without_caving is shown literally whenever present ----------
class WithoutCaving(Pane):
    def test_same_tier_without_caving_text_is_shown_literally(self):
        d = self.data(); d[RUN["ta"]]["verdict"] = "Select (a)"; d[RUN["ta"]]["verdict_no_caving"] = "Select (b)"
        dd = self.without_caving(d)
        self.assertIsNotNone(dd)  # was: dropped, because both head words are "Select"
        self.assertIn("Select (b)", plain(dd))

    def test_pending_run_keeps_its_status_and_shows_the_text(self):
        d = self.data(); r = d[RUN["ta"]]
        r["verdict"] = "Pending (1 of 3 runs)"; r["verdict_no_caving"] = "Choice (caving aside)"
        self.assertTrue(choice1k.is_pending(choice1k.validate(r) or r))
        dd = self.without_caving(d)
        self.assertIsNotNone(dd)  # was: dropped for every pending run
        self.assertIn("pending", plain(dd)); self.assertIn("Choice (caving aside)", plain(dd))

    def test_old_rules_run_keeps_its_status_and_shows_the_text(self):
        d = self.data(); r = d[RUN["ta"]]; r["project"].pop("rules"); r["verdict"] = "Choice"; r["verdict_no_caving"] = "Choice\nline two"
        dd = self.without_caving(d)
        self.assertIsNotNone(dd)  # was: dropped for every old-rules run
        self.assertIn("pending rerun", plain(dd)); self.assertIn("Choice\nline two", plain(dd))

    def test_bare_head_word_is_not_repeated_and_absent_field_adds_no_row(self):
        d = {run: proj5(THREE()) for _, run, *_ in choice1k.MODELS}  # all runs done: not pending
        d[RUN["ta"]]["verdict"] = "Choice"; d[RUN["ta"]]["verdict_no_caving"] = "Select"
        self.assertEqual(plain(self.without_caving(d)).strip(), "Select")
        d[RUN["ta"]]["verdict_no_caving"] = "Choice"  # same tier, same text: still shown (was: dropped)
        self.assertEqual(plain(self.without_caving(d)).strip(), "Choice")
        d = self.data(); d[RUN["ta"]]["verdict_no_caving"] = None
        self.assertIsNone(self.without_caving(d))


# ---------- CB-3 (C1): frame lists are not silently sliced to 15/24 ----------
class FrameBound(Pane):
    def lines(self, n):
        return [f"turn {i} hp 10/10 energy 3 block 0 hand Flick" for i in range(n)]

    def test_over_15_and_24_lines_are_kept(self):
        s = dict(F4.full()["shots"], mid=self.lines(30), end=self.lines(40), lines=999)
        v = choice1k.validate(F4.full(shots=s))["shots"]
        self.assertEqual((len(v["mid"]), len(v["end"])), (30, 40))  # was: 15 / 24, nothing said
        p = self.pane(self.data(shots=s))
        self.assertIn("turn 29 hp", p); self.assertIn("turn 39 hp", p)
        self.assertIn("MID and END are excerpts: 70 of the 999 transcript lines.", p)

    def test_over_the_shared_bound_shows_a_visible_marker(self):
        s = dict(F4.full()["shots"], mid=self.lines(SC.LIST_MAX + 7), end=self.lines(3), lines=SC.LIST_MAX + 10)
        v = choice1k.validate(F4.full(shots=s))["shots"]
        self.assertEqual(len(v["mid"]), SC.LIST_MAX + 1); self.assertEqual(v["mid"][-1], {"omitted": 7})
        self.assertEqual(choice1k.validate(dict(F4.full(), shots=v))["shots"]["mid"], v["mid"])  # idempotent re-validation
        p = self.pane(self.data(shots=s))
        own = re.sub(r"<!--bo-->.*?<!--/bo-->", "", p, flags=re.S)
        self.assertIn(html.escape(SC.lmark(7)), own)  # our marker, outside the benchmark-output markers (SVG row and <title>)
        self.assertIn(f"MID and END are excerpts: {SC.LIST_MAX + 3} of the {SC.LIST_MAX + 10} transcript lines.", p)


# ---------- CB-4 (C1): the transport marker cannot be forged by an item ----------
FORGED = SC.lmark(1)  # a real item that reads exactly like the old string marker


class MarkerBound(unittest.TestCase):
    def test_adversarial_last_item_does_not_bypass_the_bound(self):
        v = [str(i) for i in range(SC.LIST_MAX)] + [FORGED]
        out = SC.tlist(v)
        self.assertEqual(len(out), SC.LIST_MAX + 1)
        self.assertEqual(out[-1], {"omitted": 1})  # was: the forged string passed as if it were our marker, no omission shown
        self.assertNotIn(FORGED, out)
        self.assertEqual(SC.tlist(out), out)  # a real marker is carried unchanged
        v2 = [str(i) for i in range(SC.LIST_MAX)] + ["… anything"]
        self.assertEqual(SC.tlist(v2)[-1], {"omitted": 1})

    def test_marker_shaped_items_in_the_middle_are_dropped_and_counts_add_up(self):
        self.assertEqual(SC.tlist(["a", {"omitted": 4}, "b"]), ["a", "b"])
        self.assertEqual(SC.tlist(["a", {"omitted": 0}]), ["a"])
        self.assertEqual(SC.tlist(["a", {"omitted": True}]), ["a"])
        self.assertEqual(SC.tlist(["x"] * (SC.LIST_MAX + 2) + [{"omitted": 3}]), ["x"] * SC.LIST_MAX + [{"omitted": 5}])

    def test_a_short_list_holding_the_marker_text_shows_it_as_model_text(self):
        h = SC.lshown(FORGED)
        self.assertEqual(h, SC.bo(FORGED)); self.assertNotIn("c1k-tmark", h)
        self.assertIn('class="c1k-tmark"', SC.lshown({"omitted": 2})); self.assertNotIn("<!--bo-->", SC.lshown({"omitted": 2}))


from test_choice1k_showcase import PAGE, PNG, SBase, entry  # noqa: E402


class RemoteMarker(SBase):
    def test_real_projection_marks_an_adversarial_list(self):
        errs = [f"err {i}" for i in range(SC.LIST_MAX)] + [FORGED]
        files = {"desktop.png": PNG, "desktop-thumb.jpg": b"dt"}
        e = entry(files); e["capture"].update(console_first=errs, console_errors=len(errs))
        self.put_sc(RUN["crq4"], {"landing": e}, files={"landing": files})
        got = SC.parse(self.sh(SC.remote_script()))[RUN["crq4"]]["pieces"]["landing"]["capture"]["console_first"]
        self.assertEqual(got[-1], {"omitted": 1}); self.assertEqual(len(got), SC.LIST_MAX + 1)  # was: the forged string, unmarked
        self.fetch()
        notes = SC.notes(SC.load()["models"]["crq4"]["showcase"]["pieces"]["landing"])
        self.assertIn(html.escape(SC.lmark(1)), re.sub(r"<!--bo-->.*?<!--/bo-->", "", notes, flags=re.S))
        self.assertNotIn(SC.bo(FORGED), notes)


# ---------- CB-2 (C7): a transient asset failure in the real projection is not unlisting ----------
import bench_export as BX  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest.mock import patch  # noqa: E402


class TransientAsset(SBase):
    FILES = {"desktop.png": PNG, "desktop-thumb.jpg": b"dt-thumb", "phone.png": b"phone-png", "phone-thumb.jpg": b"pt-thumb"}

    def setUp(self):
        super().setUp(); t = Path(self.tmp.name)
        for name, val in (("OUT", t / "out"), ("OVERLAY", t / "overlay.json"), ("DEPLOY_DIR", t / "deploy"), ("LOCK", t / "bx.lock")):
            p = patch.object(BX, name, val); p.start(); self.addCleanup(p.stop)
        self.data = {"schema": 1, "last_try": None, "last_ok": True, "models": {
            k: {"run": run, "fetched_at": "2026-12-11T10:00:00Z", "report": choice1k.validate(proj5(THREE()))} for k, run, *_ in choice1k.MODELS}}
        self.ov = {"schema": "bench-overlay-1", "hardware": {}, "benchmarks": {}, "models": {}, "warnings": {}}
        self.dir = self.put_sc(RUN["crq4"], {"landing": entry(self.FILES)}, files={"landing": self.FILES}) / "landing"

    def export(self):
        """fetch through the real the benchmark host scripts (run locally), then a local bench release from the real projection."""
        self.fetch()
        doc, files = BX.build(self.data, SC.load(), self.ov, prev=BX.prev_release(BX.OUT))
        rel = BX.write_local(doc, files, BX.OUT)
        img = next(m for m in doc["models"] if m["key"] == "crq4")["showcase"][0]["images"]
        return rel, img

    def test_missing_unreadable_or_changed_source_file_keeps_the_previous_release_file(self):
        rel, img = self.export()
        self.assertEqual((rel / img["desktop"]).read_bytes(), PNG)
        for broken in ("missing", "changed", "directory"):
            p = self.dir / "desktop.png"
            if p.is_dir(): p.rmdir()
            elif p.exists(): p.unlink()
            if broken == "changed": p.write_bytes(b"half-written replacement")  # sha256 no longer matches the manifest
            if broken == "directory": p.mkdir()
            got = SC.parse(self.sh(SC.remote_script()))[RUN["crq4"]]["pieces"]["landing"]
            self.assertNotIn("desktop.png", got["files"]); self.assertEqual(got["held"], ["desktop.png"])
            rel, img = self.export()
            self.assertEqual(img.get("desktop"), "showcase/crq4/landing-desktop.png", broken)  # was: dropped from the release
            self.assertEqual((rel / img["desktop"]).read_bytes(), PNG, broken)
        # the local cache lost the file too: the previous release's file is kept (bench_export held path)
        for c in SC.CACHE.glob("*.png"):
            if c.read_bytes() == PNG: c.unlink()
        rel, img = self.export()
        self.assertEqual((rel / img["desktop"]).read_bytes(), PNG)

    def test_explicit_unlisting_still_drops_the_file(self):
        rel, img = self.export(); self.assertIn("desktop", img)
        files = {n: b for n, b in self.FILES.items() if n != "desktop.png"}
        self.put_sc(RUN["crq4"], {"landing": entry(files)})  # the manifest no longer lists it (the file may still be on disk)
        got = SC.parse(self.sh(SC.remote_script()))[RUN["crq4"]]["pieces"]["landing"]
        self.assertEqual(got["held"], [])
        rel, img = self.export()
        self.assertNotIn("desktop", img); self.assertFalse((rel / "showcase/crq4/landing-desktop.png").exists())
        self.assertIn("phone", img)


# ---------- S1 : no page view, no model HTML published anywhere, old wrappers cleaned up ----------
from test_bench_export import DeployBase  # noqa: E402

HTML_BITS = ("View page", "View live", "scripts off", "network blocked", "srcdoc", "view-", ".html")


class NoPageView(SBase):
    def test_ui_has_no_page_view_and_no_network_claim(self):
        self.standard(); self.fetch()
        sc = SC.load()
        for key in ("qwen4q8",):
            h = SC.block(key, "Q", sc, SC.all_assets(sc).get(key, {}), {})
            self.assertIn("<img", h)  # screenshots stay
            own = re.sub(r"<!--bo-->.*?<!--/bo-->", "", h, flags=re.S)  # console text may name page.html; that is model output
            for bit in HTML_BITS: self.assertNotIn(bit, own, bit)  # was: "View page (scripts off)" -> view-<hex>.html
            self.assertFalse(re.findall(r'(?:href|src)="[^"]*\.html', h))
        btn, pane = choice1k.tab(gen_bars())
        for bit in ("View page", "network blocked", "srcdoc"): self.assertNotIn(bit, pane, bit)

    def test_no_asset_or_published_file_is_html(self):
        self.standard(); self.fetch()
        for pieces in SC.all_assets().values():
            for a in pieces.values():
                self.assertNotIn("view", a); self.assertNotIn("page.html", a)  # was: a "view" wrapper per cached page
                for fname, _ in a.values(): self.assertRegex(fname, r"^[0-9a-f]{64}\.(png|jpg|mp4)$")
        names = SC.publish_assets(self.tmp.name)
        self.assertTrue(names); self.assertFalse([n for n in names if n.endswith(".html")])
        self.assertFalse(hasattr(SC, "wrapper")); self.assertFalse(hasattr(SC, "view_name"))




class BenchReleaseContents(DeployBase):
    def test_export_refuses_any_html_showcase_file(self):
        doc, files = BX.build(self.data, self.sc, self.ov)
        src = next(iter(files.values()))
        for bad in ("showcase/qwen/landing-view.html", "showcase/qwen/view-" + "a" * 24 + ".html", "showcase/qwen/page.html", "page.html"):
            with self.assertRaises(ValueError): BX.write_local(doc, dict(files, **{bad: src}), BX.OUT)  # was: written into the release
        rel = BX.write_local(doc, files, BX.OUT)
        self.assertFalse([p for p in rel.rglob("*") if p.suffix == ".html"])
        self.assertNotIn(".html", json.dumps(doc)); self.assertNotIn("page.html", json.dumps(doc))
        (rel / "showcase/qwen/landing-view.html").write_text("<html>planted</html>")
        with self.assertRaises(BX.Refused): BX.site_manifest(rel, self.app)  # was: deployed as a site file

    def test_upgrade_never_carries_an_old_wrapper_forward(self):
        rc, out = self.deploy(self.release()); self.assertEqual(rc, 0, out)
        cur = (self.stack / "www/current").resolve()
        for planted in ("showcase/qwen/landing-view.html", "showcase/qwen/view-" + "a" * 24 + ".html", "view.html"):
            (cur / planted).write_text("<!doctype html>old wrapper"); (cur / planted).chmod(0o644)
        rc, out = self.deploy(self.release(now="2026-12-11T13:00:00Z")); self.assertEqual(rc, 0, out)
        new = (self.stack / "www/current").resolve(); self.assertNotEqual(new, cur)
        self.assertFalse([p for p in new.rglob("*.html") if p.name != "index.html"], out)  # cp -al copy, then dropped + counted
        self.assertEqual(set(self.site()), set(BX.site_manifest(BX.prev_release(BX.OUT)[0], self.app)))


if __name__ == "__main__":
    unittest.main()
