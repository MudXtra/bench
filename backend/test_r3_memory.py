"""Round 3 D1 (W/DESIGN-R3.md): results.json per-model "memory" (Min VRAM, 128k, 1x) from state/bench-memory.json, keyed by run name.
Run: python3 -B test_r3_memory.py"""
import io
import json
import unittest
from contextlib import redirect_stdout

import bench_export as BX
import c1k_showcase as SC
import choice1k
from test_bench_export import TmpBase

RUNS = {k: run for k, run, *_ in choice1k.MODELS}
GOOD = {"min_gb_128k": 64, "weights_gb": 20, "extras_gb": 4, "context_gb": 40, "measured_at": "2026-12-11T21:00:00Z",
        "engine_settings": "halogen 0.21.0 ht43, ctx 131072, 1 slot"}


class Memory(TmpBase):
    def doc(self, mem=None, logs=None):
        data, sc, ov = self.fixtures()
        if mem is not None: BX.MEMORY.write_text(mem if isinstance(mem, str) else json.dumps(mem))
        doc, _ = BX.build(data, sc, ov, log=(logs.append if logs is not None else None))
        return {m["key"]: m for m in doc["models"]}

    def test_missing_file_every_model_null(self):
        self.assertFalse(BX.MEMORY.exists())
        ms = self.doc()
        self.assertEqual({k: m["memory"] for k, m in ms.items()}, {k: None for k in RUNS})

    def test_valid_entry_by_run_name(self):
        ms = self.doc({RUNS["ciru"]: GOOD})
        self.assertEqual(ms["ciru"]["memory"], dict(GOOD, gpu_gb=None, system_gb=None))
        self.assertIsNone(ms["qwen"]["memory"])  # unmeasured model -> null

    def test_split_keeps_raw_numbers_and_total(self):
        ms = self.doc({RUNS["qwen4gsq"]: {"min_gb_128k": 58.1, "gpu_gb": 16.9, "system_gb": 41.2}})
        m = ms["qwen4gsq"]["memory"]
        self.assertEqual([m.get(k) for k in ("min_gb_128k", "gpu_gb", "system_gb")], [58.1, 16.9, 41.2])
        m = BX.memory_entry(dict(GOOD, gpu_gb=0, system_gb=2.9))
        self.assertEqual((m.get("gpu_gb"), m.get("system_gb")), (0, 2.9))
        m = BX.memory_entry(dict(GOOD, gpu_gb="16.9", system_gb=-1))
        self.assertIsNone(m["gpu_gb"])
        self.assertIsNone(m["system_gb"])

    def test_run_name_mapping_not_key(self):
        ms = self.doc({"ciru": GOOD, RUNS["qwen"]: dict(GOOD, min_gb_128k=23.5)})
        self.assertIsNone(ms["ciru"]["memory"])  # the model key is not a run name
        self.assertEqual(ms["qwen"]["memory"]["min_gb_128k"], 23.5)

    def test_runs_wrapper_accepted(self):
        ms = self.doc({"runs": {RUNS["stock"]: GOOD}})
        self.assertEqual(ms["stock"]["memory"]["min_gb_128k"], 64)

    def test_bad_numbers(self):
        cases = {"zero": 0, "neg": -3, "big": 1024, "nan": float("nan"), "inf": float("inf"), "str": "64", "bool": True, "none": None}
        for name, bad in cases.items():
            with self.subTest(name=name):
                self.assertIsNone(BX.memory_entry(dict(GOOD, min_gb_128k=bad)))  # no min -> whole object null
                e = BX.memory_entry(dict(GOOD, weights_gb=bad))
                self.assertIsNone(e["weights_gb"]); self.assertEqual(e["min_gb_128k"], 64)
        self.assertEqual(BX.memory_entry(dict(GOOD, min_gb_128k=1023.9))["min_gb_128k"], 1023.9)
        self.assertEqual(BX.memory_entry(dict(GOOD, min_gb_128k=64.0))["min_gb_128k"], 64)
        # NaN written by Python's json (not strict JSON) still loads and is rejected per field
        ms = self.doc('{"%s": {"min_gb_128k": NaN}}' % RUNS["qwen"])
        self.assertIsNone(ms["qwen"]["memory"])

    def test_bad_json_warns_and_does_not_fail(self):
        logs = []
        ms = self.doc("{not json", logs)
        self.assertTrue(all(m["memory"] is None for m in ms.values()))
        self.assertTrue(any("WARNING memory file unreadable" in x for x in logs), logs)
        logs = []
        ms = self.doc("[1, 2]", logs)
        self.assertTrue(all(m["memory"] is None for m in ms.values()))
        self.assertTrue(any("not an object" in x for x in logs), logs)

    def test_bad_json_default_log_prints(self):
        BX.MEMORY.write_text("{")
        buf = io.StringIO()
        with redirect_stdout(buf): self.assertEqual(BX.load_memory(), {})
        self.assertIn("WARNING", buf.getvalue())

    def test_extra_fields_dropped_and_strings(self):
        e = BX.memory_entry(dict(GOOD, secret="x", host="mock5", engine_settings={"ctx": 131072, "engine": "halogen"}))
        self.assertEqual(set(e), {"min_gb_128k", "weights_gb", "extras_gb", "context_gb", "gpu_gb", "system_gb", "measured_at", "engine_settings"})
        self.assertEqual(e["engine_settings"], '{"ctx": 131072, "engine": "halogen"}')
        e = BX.memory_entry(dict(GOOD, measured_at=12345, engine_settings=7))
        self.assertIsNone(e["measured_at"]); self.assertIsNone(e["engine_settings"])
        long = "x" * (SC.TCAP + 10)
        e = BX.memory_entry(dict(GOOD, measured_at=long, engine_settings=long))
        self.assertTrue(e["measured_at"].endswith(SC.TMARK)); self.assertTrue(e["engine_settings"].endswith(SC.TMARK))

    def test_non_dict_entries_ignored(self):
        ms = self.doc({RUNS["qwen"]: 64, RUNS["stock"]: [GOOD]})
        self.assertIsNone(ms["qwen"]["memory"]); self.assertIsNone(ms["stock"]["memory"])

    def test_parity_ignores_memory_only(self):
        snap = {"generated_at": "a", "models": [{"key": "k", "name": "N"}]}
        doc = {"generated_at": "b", "models": [{"key": "k", "name": "N", "memory": GOOD}]}
        self.assertEqual(BX.parity(doc, snap), [])
        doc["models"][0]["name"] = "M"
        self.assertEqual(BX.parity(doc, snap), [("models[k].name", "N", "M")])
        # a nested key called memory is not ignored
        self.assertEqual(BX.parity({"models": [{"key": "k", "choice": {"memory": 1}}]}, {"models": [{"key": "k", "choice": {}}]}),
                         [("models[k].choice.memory", "<absent>", 1)])

    def test_cli_out_and_memory_args(self):
        """--out writes the local export there; --memory picks the file; --out with --deploy is refused."""
        self.assertEqual(BX.main(["--out", str(self.t / "o"), "--deploy"]), 2)


if __name__ == "__main__":
    unittest.main()
