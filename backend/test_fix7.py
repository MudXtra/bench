"""Fix round 7 . Each test fails on the fix-6 code."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bench_export as BX
import c1k_showcase as SC

PROD = getattr(BX, "APP_PROD_MARK", b"BENCH-BUILD-PRODUCTION-3f9a1c7e")
TEST = getattr(BX, "APP_TEST_MARK", b"BENCH-BUILD-TEST-ONLY-NOSNAP-8e27d4b1")


def tracking_fsync():
    """(patched os.fsync, list of fsynced directory paths in order)."""
    seen, real = [], os.fsync
    def fsync(fd):
        try:
            tgt = os.readlink(f"/proc/self/fd/{fd}")
            if os.path.isdir(tgt): seen.append(tgt)
        except OSError: pass
        real(fd)
    return fsync, seen


class FreshDirs(unittest.TestCase):
    def test_every_new_directory_is_linked_durably_from_its_parent(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t); path = base / "a" / "b" / "c" / "pending.json"
            fsync, seen = tracking_fsync()
            with patch.object(os, "fsync", fsync): SC.write_atomic(path, b"{}")
            self.assertEqual(path.read_bytes(), b"{}")
            for parent in (base, base / "a", base / "a" / "b"):  # each created dir's parent, before the file's dir itself
                self.assertIn(str(parent), seen)  # was: only base/a/b/c (the file's own dir)
            self.assertLess(seen.index(str(base)), seen.index(str(base / "a")))
            self.assertLess(seen.index(str(base / "a" / "b")), seen.index(str(base / "a" / "b" / "c")))




@unittest.skipUnless(hasattr(BX, "app_identity"), "no app identity check in this tree (round-3 RC only)")
class Symlinks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); t = Path(self.tmp.name)
        self.rel = t / "rel"; self.rel.mkdir(); (self.rel / "results.json").write_text("{}")
        self.other = t / "nosnap"; self.other.mkdir(); (self.other / "ResultsPage.wasm").write_bytes(b"x" + TEST)
        self.app = t / "app"; (self.app / "_framework").mkdir(parents=True); (self.app / "index.html").write_text("<html>")
        (self.app / "_framework/prod-marker.bin").write_bytes(b"x" + PROD)

    def test_a_symlinked_test_wasm_beside_a_production_marker_is_refused(self):
        (self.app / "_framework/ResultsPage.wasm").symlink_to(self.other / "ResultsPage.wasm")
        with self.assertRaises(BX.Refused) as c: BX.site_manifest(self.rel, self.app)  # was: accepted, and deployed the test wasm
        self.assertIn("symlink", str(c.exception))

    def test_a_symlinked_directory_is_refused(self):
        (self.app / "_content").symlink_to(self.other, target_is_directory=True)
        with self.assertRaises(BX.Refused): BX.site_manifest(self.rel, self.app)

    def test_a_symlinked_app_dir_is_refused(self):
        link = Path(self.tmp.name) / "applink"; link.symlink_to(self.app, target_is_directory=True)
        with self.assertRaises(BX.Refused): BX.site_manifest(self.rel, link)

    def test_plain_production_app_still_passes(self):
        self.assertIn("results.json", BX.site_manifest(self.rel, self.app))


if __name__ == "__main__":
    unittest.main()
