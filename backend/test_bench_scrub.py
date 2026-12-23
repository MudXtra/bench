"""The scanner behind the Showcase asset check and the note check (bench_scrub.py), and the seam in c1k_showcase.py that uses it.
Every positive below is built from pieces at run time, so this file holds nothing a secret scanner would flag.
Run: python3 -B -m unittest test_bench_scrub (from backend/)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bench_scrub as S
import c1k_showcase as SC

TOKEN = "gh" + "p_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"      # shaped like a hosting-service token
KEYBLOCK = "-----BEGIN " + "RSA PRIV" + "ATE KEY-----"
AWS = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
ASSIGN = 'api_key = "' + "x9Zq" * 4 + '"'
HOMEPATH = "opened /home/someone/projects/app.js"


def write(d, name, obj):
    p = Path(d) / name
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj))
    return str(p)


GOOD = {"schema": S.SCHEMA,
        "asset": [{"name": "internal name", "pattern": r"(?i)\bfrobnitz-host\b"}],
        "prose": [{"name": "internal name", "pattern": r"(?i)\bquillfeather\b"}]}


class Generic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = write(self.tmp.name, "p.json", GOOD)
        self.checks = S.asset_checks(self.path)

    def hit(self, text): return S.hits(text, self.checks)

    def test_secret_shapes_are_flagged(self):
        for text in (TOKEN, KEYBLOCK, AWS, ASSIGN, "Authorization: bearer " + "Zk3" * 8 + "==", "op://" + "Vault/Item/field"):
            self.assertIn("secret-like", self.hit(f"x {text} y"), text)

    def test_home_style_paths_are_flagged(self):
        self.assertIn("internal path", self.hit(HOMEPATH))
        self.assertIn("internal path", self.hit(r"C:\Users\someone\Desktop"))
        self.assertIn("internal path", self.hit("/mnt/data1/x"))

    def test_ordinary_page_text_is_clean(self):
        for text in ("<p>Fictional server 10.1.2.3:8080 and ops@example.com are not ours.</p>",
                     "fetch('/data/stats.json'); // relative url", "the token budget is 4096 tokens", "a password field label",
                     "https://fonts.example.org/css?family=x", "/api/v1/items", "Please enter your secret word below"):
            self.assertEqual(self.hit(text), [], text)

    def test_private_patterns_come_only_from_the_file(self):
        self.assertEqual(S.hits("see frobnitz-host", [c for c in S._generic()]), [])        # not built in
        self.assertEqual(self.hit("see FROBNITZ-HOST today"), ["internal name"])             # from the file


class Split(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = write(self.tmp.name, "p.json", GOOD)

    def test_prose_patterns_apply_to_notes_not_pages(self):
        page, note = S.asset_checks(self.path), S.note_checks(self.path)
        self.assertEqual(S.hits("quillfeather wrote this", page), [])
        self.assertEqual(S.hits("quillfeather wrote this", note), ["internal name"])

    def test_notes_also_get_the_asset_patterns_and_the_generic_ones(self):
        note = S.note_checks(self.path)
        self.assertEqual(S.hits("frobnitz-host", note), ["internal name"])
        self.assertEqual(S.hits(TOKEN, note), ["secret-like"])


class FailClosed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)

    def test_unset_missing_and_malformed_all_raise(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(S.ENV, None)
            with self.assertRaises(S.ScrubConfigError): S.asset_checks()
            with self.assertRaises(S.ScrubConfigError): S.require_config()
        with self.assertRaises(S.ScrubConfigError): S.asset_checks(str(Path(self.tmp.name) / "nope.json"))
        for body in ("not json", "[]", {"schema": "other"}, {"schema": S.SCHEMA, "asset": [], "prose": "x"},
                     {"schema": S.SCHEMA, "asset": [{"name": "n"}], "prose": []},
                     {"schema": S.SCHEMA, "asset": [{"name": "n", "pattern": "("}], "prose": []},
                     {"schema": S.SCHEMA, "asset": [1], "prose": []}, {"schema": S.SCHEMA, "asset": []}):
            p = write(self.tmp.name, "bad.json", body)
            with self.assertRaises(S.ScrubConfigError, msg=str(body)): S.note_checks(p)

    def test_empty_lists_are_a_valid_file(self):
        p = write(self.tmp.name, "empty.json", {"schema": S.SCHEMA, "asset": [], "prose": []})
        S.require_config(p)
        self.assertEqual(S.hits(TOKEN, S.asset_checks(p)), ["secret-like"])

    def test_the_example_file_in_the_repo_loads(self):
        S.require_config(str(Path(__file__).resolve().parent / "scrub-patterns.example.json"))


class Seam(unittest.TestCase):
    """c1k_showcase asks bench_scrub, not any site generator."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        p = write(self.tmp.name, "p.json", GOOD)
        env = patch.dict(os.environ, {S.ENV: p}); env.start(); self.addCleanup(env.stop)

    def test_asset_problems_and_hits(self):
        self.assertEqual(SC.asset_problems("<p>hello</p>"), [])
        self.assertEqual(SC.asset_problems(f"<p>{TOKEN}</p>"), ["secret-like"])
        self.assertEqual(SC.asset_problems("<p>frobnitz-host</p>"), ["internal name"])
        self.assertEqual([n for n, _ in SC.asset_hits(HOMEPATH)], ["internal path"])

    def test_encoded_variants_are_still_decoded(self):
        self.assertEqual(SC.asset_problems("<p>frob&#110;itz-host</p>"), ["internal name"])
        self.assertEqual(SC.asset_problems("<script>var h='frob'+'nitz-host'</script>"), ["internal name"])
        import base64
        self.assertEqual(SC.asset_problems("atob('" + base64.b64encode(b"see frobnitz-host now").decode() + "')"), ["internal name"])

    def test_note_ok_uses_prose_and_asset_checks(self):
        self.assertTrue(SC.note_ok("Tested on the standard rig."))
        self.assertFalse(SC.note_ok("by quillfeather"))
        self.assertFalse(SC.note_ok("frobnitz-host"))
        self.assertFalse(SC.note_ok(TOKEN))

    def test_the_seam_fails_closed_without_config(self):
        with patch.dict(os.environ):
            os.environ.pop(S.ENV)
            for fn in (SC.asset_problems, SC.asset_hits, SC.note_ok):
                with self.assertRaises(S.ScrubConfigError): fn("text")

    def test_no_site_generator_module_is_imported(self):
        import sys
        self.assertNotIn("public", sys.modules)
        self.assertNotIn("import public", Path(SC.__file__).read_text())


if __name__ == "__main__":
    unittest.main()
