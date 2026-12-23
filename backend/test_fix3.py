"""Fix round 3: invalid showcase metadata is held, an invalid container is an invalid projection, explicit unlisting still drops the file.
(The verify-set tests of this round belonged to the deploy module that is not part of this repo and are left out.)"""
import unittest
from pathlib import Path
from unittest.mock import patch

import bench_export as BX
import c1k_showcase as SC
import choice1k
from test_choice1k import RUN
from test_choice1k_fixes5 import THREE, proj5
from test_choice1k_showcase import PNG, SBase, entry



# ---------- CB-1 (C7): invalid metadata is held, an invalid container is an invalid projection, unlisting still drops ----------
class Projection(SBase):
    FILES = {"desktop.png": PNG, "desktop-thumb.jpg": b"dt-thumb", "phone.png": b"phone-png", "phone-thumb.jpg": b"pt-thumb"}

    def setUp(self):
        super().setUp(); t = Path(self.tmp.name)
        for name, val in (("OUT", t / "out"), ("OVERLAY", t / "overlay.json"), ("DEPLOY_DIR", t / "deploy"), ("LOCK", t / "bx.lock")):
            p = patch.object(BX, name, val); p.start(); self.addCleanup(p.stop)
        self.data = {"schema": 1, "last_try": None, "last_ok": True, "models": {
            k: {"run": run, "fetched_at": "2026-12-11T10:00:00Z", "report": choice1k.validate(proj5(THREE()))} for k, run, *_ in choice1k.MODELS}}
        self.ov = {"schema": "bench-overlay-1", "hardware": {}, "benchmarks": {}, "models": {}, "warnings": {}}
        self.put_sc(RUN["crq4"], {"landing": entry(self.FILES)}, files={"landing": self.FILES})

    def export(self):
        """fetch through the real the benchmark host projection script (run locally), then a local bench release. -> (fetch ok, release, images)"""
        ok = self.fetch()
        doc, files = BX.build(self.data, SC.load(), self.ov, prev=BX.prev_release(BX.OUT))
        rel = BX.write_local(doc, files, BX.OUT)
        return ok, rel, next(m for m in doc["models"] if m["key"] == "crq4")["showcase"][0]["images"]

    def manifest(self, pieces):
        self.put_sc(RUN["crq4"], pieces, at="2026-12-10T11:00:00Z")
        return SC.parse(self.sh(SC.remote_script()))[RUN["crq4"]]

    def test_listed_entry_with_bad_metadata_is_held_end_to_end(self):
        ok, rel, img = self.export(); self.assertTrue(ok); self.assertIn("desktop", img)
        for why, bad in (("no sha", {"bytes": len(PNG)}), ("malformed sha", {"sha256": "Z" * 64, "bytes": 3}),
                         ("short sha", {"sha256": "ab", "bytes": 3}), ("string", "desktop.png"), ("null", None), ("list", [1])):
            e = entry(self.FILES); e["files"]["desktop.png"] = bad
            got = self.manifest({"landing": e})["pieces"]["landing"]
            self.assertEqual(got["held"], ["desktop.png"], why)  # was: [] (read as unlisting)
            ok, rel, img = self.export()
            self.assertEqual(img.get("desktop"), "showcase/crq4/landing-desktop.png", why)  # was: dropped
            self.assertEqual((rel / img["desktop"]).read_bytes(), PNG, why)
            self.assertIn("desktop.png", SC.load()["models"]["crq4"]["showcase"]["pieces"]["landing"]["files"], why)

    def test_malformed_container_keeps_the_previous_projection(self):
        ok, rel, img = self.export(); self.assertTrue(ok)
        before = SC.load()["models"]["crq4"]["showcase"]
        def with_files(v):
            e = entry(self.FILES); e["files"] = v; return {"landing": e}
        cases = [("files list", with_files([])), ("files string", with_files("x")), ("files null", with_files(None)),
                 ("piece string", {"landing": "oops"}), ("pieces list", [])]
        for why, pieces in cases:
            got = self.manifest(pieces)
            self.assertTrue(got.get("invalid") or any(isinstance(v, dict) and v.get("invalid") for v in (got.get("pieces") or {}).values()), why)
            ok, rel, img = self.export()
            self.assertFalse(ok, why)  # an invalid projection is transient: the fetch is not "ok"
            self.assertEqual(SC.load()["models"]["crq4"]["showcase"], before, why)  # was: an empty file list
            for k, n in (("desktop", "desktop"), ("phone", "phone")):
                self.assertEqual(img.get(k), f"showcase/crq4/landing-{n}.png", why)
            self.assertEqual((rel / img["desktop"]).read_bytes(), PNG, why)

    def test_explicit_unlisting_still_drops_the_file(self):
        ok, rel, img = self.export(); self.assertIn("desktop", img)
        files = {n: b for n, b in self.FILES.items() if n != "desktop.png"}
        got = self.manifest({"landing": entry(files)})["pieces"]["landing"]  # the name is gone from a valid container
        self.assertEqual(got["held"], []); self.assertNotIn("invalid", got)
        ok, rel, img = self.export()
        self.assertTrue(ok); self.assertNotIn("desktop", img); self.assertFalse((rel / "showcase/crq4/landing-desktop.png").exists())
        self.assertIn("phone", img)
        self.manifest({"landing": entry({})})  # a valid, empty container: everything unlisted
        ok, rel, img = self.export()
        self.assertTrue(ok); self.assertNotIn("phone", img); self.assertNotIn("desktop", img)


if __name__ == "__main__":
    unittest.main()
