"""Fix round 8 an interrupted directory creation is made durable on retry. Fails on the fix-7 code."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import c1k_showcase as SC
from test_fix7 import tracking_fsync


class InterruptedCreation(unittest.TestCase):
    def test_a_retry_links_a_dir_left_unsynced_by_a_crashed_run(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t); d = base / "a" / "b"
            # run 1 dies between mkdir and the parent fsync: the dirs exist, their links were never fsynced
            def dies(fd): raise KeyboardInterrupt
            with patch.object(os, "fsync", dies), self.assertRaises(KeyboardInterrupt): SC.write_atomic(d / "p.json", b"{}")
            self.assertTrue(d.is_dir())
            fsync, seen = tracking_fsync()
            with patch.object(os, "fsync", fsync): SC.write_atomic(d / "p.json", b"{}")  # the retry
            for parent in (base, base / "a"):
                self.assertIn(str(parent), seen)  # was: skipped, because the dirs already existed

    def test_an_fsync_error_aborts_the_save(self):
        with tempfile.TemporaryDirectory() as t:
            def eio(fd): raise OSError(5, "EIO")
            with patch.object(os, "fsync", eio), self.assertRaises(OSError): SC.write_atomic(Path(t) / "x" / "p.json", b"{}")


if __name__ == "__main__":
    unittest.main()
