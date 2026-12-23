"""Fix round 4 . Each test fails on the fix-3 code (W/tmp/pre-fix4)."""
import unittest

import bench_export as BX
import c1k_showcase as SC
from test_choice1k import RUN
from test_fix3 import Projection


class NullPiece(Projection):
    def test_present_null_piece_is_invalid_and_keeps_the_previous_files(self):
        ok, rel, img = self.export(); self.assertTrue(ok); self.assertIn("desktop", img)
        before = SC.load()["models"]["crq4"]["showcase"]
        got = self.manifest({"landing": None})
        self.assertEqual(got["pieces"]["landing"].get("invalid"), "piece")  # was: {"status": "not_run"}
        ok, rel, img = self.export()
        self.assertFalse(ok); self.assertEqual(SC.load()["models"]["crq4"]["showcase"], before)
        self.assertEqual((rel / img["desktop"]).read_bytes(), self.FILES["desktop.png"])

    def test_absent_piece_is_still_not_run(self):
        got = self.manifest({})
        self.assertEqual(got["pieces"]["landing"], {"status": "not_run"})


@unittest.skipUnless(hasattr(BX, "memory_entry"), "round-3 memory export not in this tree")
class HugeNumbers(unittest.TestCase):
    def test_oversized_integers_are_rejected_not_raised(self):
        self.assertIsNone(BX.memory_entry({"min_gb_128k": 10 ** 400}))  # was: OverflowError
        e = BX.memory_entry({"min_gb_128k": 64, "weights_gb": 10 ** 400, "extras_gb": -(10 ** 400), "context_gb": 1024})
        self.assertEqual((e["min_gb_128k"], e["weights_gb"], e["extras_gb"], e["context_gb"]), (64, None, None, None))
        self.assertEqual(BX.memory_entry({"min_gb_128k": 1023})["min_gb_128k"], 1023)


if __name__ == "__main__":
    unittest.main()
