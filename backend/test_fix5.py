"""Fix round 5 . Each test fails on the fix-4 code ."""
import gzip
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bench_export as BX
import c1k_showcase as SC

PROD = getattr(BX, "APP_PROD_MARK", b"BENCH-BUILD-PRODUCTION-3f9a1c7e")
TEST = getattr(BX, "APP_TEST_MARK", b"BENCH-BUILD-TEST-ONLY-NOSNAP-8e27d4b1")


# ---------- #1: the pending-removal record is durable (directory fsync) before the remote removal ----------
class DirFsync(unittest.TestCase):
    def test_write_atomic_fsyncs_the_directory_after_the_rename(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "state" / "x.json"; events = []
            real_fsync, real_replace = os.fsync, os.replace
            def fsync(fd):
                events.append(("fsync", os.path.isdir(f"/proc/self/fd/{fd}") or os.path.isdir(os.readlink(f"/proc/self/fd/{fd}")))); real_fsync(fd)
            def replace(a, b): events.append(("replace", None)); real_replace(a, b)
            with patch.object(os, "fsync", fsync), patch.object(os, "replace", replace): SC.write_atomic(path, b"{}")
            self.assertEqual(path.read_bytes(), b"{}")
            self.assertIn(("fsync", True), events)  # was: only the file was fsynced
            last_dir = len(events) - 1 - events[::-1].index(("fsync", True))  # fix 7: new-parent fsyncs may come first
            self.assertLess(events.index(("replace", None)), last_dir)




# ---------- #2: only a production build can be deployed; the test-only no-snapshot build never can ----------
@unittest.skipUnless(hasattr(BX, "app_identity") or os.environ.get("FIX5_FAILS_BEFORE"), "no app identity check in this tree (round-3 RC only)")
class AppIdentity(unittest.TestCase):
    def app(self, files):
        d = Path(self.tmp.name) / "app"
        for rel, b in files.items():
            (d / rel).parent.mkdir(parents=True, exist_ok=True); (d / rel).write_bytes(b)
        return d

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.rel = Path(self.tmp.name) / "rel"; self.rel.mkdir(); (self.rel / "results.json").write_text("{}")

    def refused(self, app):
        with self.assertRaises(BX.Refused) as c: BX.site_manifest(self.rel, app)
        return str(c.exception)

    def test_production_build_is_accepted(self):
        m = BX.site_manifest(self.rel, self.app({"index.html": b"<html>", "_framework/ResultsPage.abc.wasm": b"x" + PROD + b"y"}))
        self.assertIn("results.json", m)

    def test_test_only_build_is_refused_even_renamed_or_compressed(self):
        for why, files in (("as built", {"_framework/ResultsPage.abc.wasm": b"x" + TEST}),
                           ("renamed file", {"_framework/app.bin": b"x" + TEST, "_framework/ResultsPage.wasm": b"x" + PROD}),
                           ("gz only", {"_framework/ResultsPage.wasm.gz": gzip.compress(b"x" + TEST), "_framework/other.wasm": b"x" + PROD})):
            self.assertIn("test-only", self.refused(self.app(dict({"index.html": b"<html>"}, **files))), why)  # was: accepted
            import shutil; shutil.rmtree(Path(self.tmp.name) / "app")

    def test_no_identity_is_refused(self):
        self.assertIn("production build identity", self.refused(self.app({"index.html": b"<html>", "_framework/x.wasm": b"wasm"})))


if __name__ == "__main__":
    unittest.main()
