"""No-filter rule (owner request) + bench feed : the R9 scrub markers, the bench exporter, its local output and its
the deploy host deploy (the real shell scripts against a temp dir through a fake `pct`, as in test_c1k_showcase_deploy).
Run: python3 -B test_bench_export.py"""
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import bench_export as BX
import c1k_showcase as SC
import choice1k
import test_support  # noqa: F401  (sets the throwaway scrub pattern file)
from test_support import FAKE_PCT
from test_choice1k_fixes5 import THREE, proj5

HERE = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()




class TmpBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); t = self.t = Path(self.tmp.name)
        for mod, name, val in ((SC, "CACHE", t / "cache"), (SC, "OVERLAY", t / "overlay.json"), (BX, "OVERLAY", t / "overlay.json"),
                               (BX, "OUT", t / "out"), (BX, "DEPLOY_DIR", t / "deploy"), (BX, "MEMORY", t / "memory.json"), (BX, "LOCK", t / "bx.lock"),
                               (choice1k, "STATE", t / "c1k.json"), (SC, "STATE", t / "sc.json")):
            p = patch.object(mod, name, val); p.start(); self.addCleanup(p.stop)
        (t / "cache").mkdir()

    def cache(self, data, name):
        p = SC.CACHE / f"{sha(data)}.{SC.EXT[name]}"; p.write_bytes(data); return {"sha256": sha(data), "bytes": len(data)}

    def fixtures(self, warn=None):
        runs = {k: run for k, run, *_ in choice1k.MODELS}
        data = {"schema": 1, "models": {}, "last_try": None, "last_ok": True}
        for k, run in runs.items():
            data["models"][k] = {"run": run, "fetched_at": "2026-12-11T10:00:00Z", "report": choice1k.validate(proj5(THREE(), verdict="Select (project passed 1 of 3 runs)"))}
        files = {n: self.cache(f"{n}-bytes".encode(), n) for n in ("desktop.png", "phone.png", "desktop-thumb.jpg", "phone-thumb.jpg", "clip.mp4", "poster.jpg", "page.html")}
        sc = {"schema": 1, "last_try": None, "last_ok": True, "models": {"qwen": {"run": runs["qwen"], "showcase": {
            "generated_at": "2026-12-10T10:00:00Z", "tag": "original", "pieces": {
                "landing": {"status": "ok", "files": {n: f for n, f in files.items() if n not in ("clip.mp4", "poster.jpg")}},
                "dashboard": {"status": "no_output", "files": {}}}}}}}
        ov = {"schema": "bench-overlay-1", "hardware": {"chip": "X"}, "benchmarks": {"choice": {"name": "Choice 1K"}},
              "models": {"qwen": {"base_model": "B", "weights": "W", "prime2k": {"status": "queued"}}}, "warnings": warn or {}}
        return data, sc, ov


class Exporter(TmpBase):
    def test_shape_and_every_piece_listed(self):
        data, sc, ov = self.fixtures()
        doc, files = BX.build(data, sc, ov, now="2026-12-11T12:00:00Z")
        self.assertEqual((doc["schema"], doc["generated_at"], doc["hardware"]), ("local-ai-results-2", "2026-12-11T12:00:00Z", {"chip": "X"}))
        self.assertEqual([m["key"] for m in doc["models"]], [m[0] for m in choice1k.MODELS])
        q = doc["models"][0]
        self.assertEqual((q["base_model"], q["weights"], q["prime2k"]), ("B", "W", {"status": "queued"}))
        self.assertEqual(q["choice"]["verdict"], "Select (project passed 1 of 3 runs)"); self.assertEqual(q["choice"]["verdict_label"], "Select")
        self.assertEqual([(p["piece"], p["status"]) for p in q["showcase"]], [("landing", "ok"), ("dashboard", "no_output")])
        self.assertEqual(q["showcase"][0]["images"], {k: f"showcase/qwen/landing-{k}.{SC.EXT[n]}" for k, n in BX.KINDS if n not in ("clip.mp4", "poster.jpg")})
        self.assertEqual(set(files), set(q["showcase"][0]["images"].values()))
        for m in doc["models"][1:]: self.assertEqual([p["status"] for p in m["showcase"]], ["not_run", "not_run"])
        self.assertNotIn("page.html", json.dumps(doc))  # the model page is never a site file (it is only inside the ai page wrapper)

    def test_warning_is_carried_never_filtered(self):
        data, sc, ov = self.fixtures(warn={"qwen": {"landing": "Flashing images"}})
        SC.OVERLAY.write_text(json.dumps(ov))
        doc, files = BX.build(data, sc, BX.load_overlay(SC.OVERLAY))
        p = doc["models"][0]["showcase"][0]
        self.assertEqual(p["warning"], "Flashing images"); self.assertEqual(len(p["images"]), 4); self.assertEqual(len(files), 4)
        self.assertNotIn("warning", doc["models"][0]["showcase"][1])

    def test_superseded_original_is_shown_with_the_pending_marker(self):
        data, sc, ov = self.fixtures()
        data["models"]["ta"]["report"] = dict(data["models"]["ta"]["report"], source="original")
        doc, _ = BX.build(data, sc, ov)
        ta = next(m for m in doc["models"] if m["key"] == "ta")
        self.assertEqual(ta["choice"]["verdict_label"], "invalid, pending re-score"); self.assertIsNotNone(ta["choice"]["questions_pct"])


    def test_parity_lists_differences(self):
        a = {"generated_at": "x", "models": [{"key": "k", "choice": {"verdict": "Choice"}}]}
        b = {"generated_at": "y", "models": [{"key": "k", "choice": {"verdict": "Select"}, "new": 1}]}
        self.assertEqual(BX.parity(b, a), [("models[k].choice.verdict", "Choice", "Select"), ("models[k].new", "<absent>", 1)])

    def test_seed_overlay_refuses_to_overwrite(self):
        snap = self.t / "snap.json"; snap.write_text(json.dumps({"hardware": {"a": 1}, "benchmarks": {}, "models": [{"key": "q", "base_model": "B", "weights": None, "prime2k": None}]}))
        ov = BX.seed_overlay(snap, self.t / "ov.json")
        self.assertEqual((ov["models"]["q"]["base_model"], ov["warnings"]), ("B", {}))
        with self.assertRaises(FileExistsError): BX.seed_overlay(snap, self.t / "ov.json")


class LocalOutput(TmpBase):
    def test_atomic_symlink_swap_and_pruning(self):
        data, sc, ov = self.fixtures()
        rels = []
        for i in range(5):
            doc, files = BX.build(data, sc, ov, now=f"2026-12-11T12:00:0{i}Z")
            rels.append(BX.write_local(doc, files, BX.OUT, keep=3))
        cur = BX.OUT / "current"
        self.assertTrue(cur.is_symlink()); self.assertEqual(os.readlink(cur), f"releases/{rels[-1].name}")
        self.assertEqual(json.loads((cur / "results.json").read_text())["generated_at"], "2026-12-11T12:00:04Z")
        self.assertEqual(len([p for p in (BX.OUT / "releases").iterdir()]), 3)
        self.assertTrue((cur / "showcase/qwen/landing-desktop.png").is_file())
        self.assertFalse(list((BX.OUT / "releases").glob(".*")))  # no temp dir left behind

    def test_a_failed_write_keeps_the_last_good_release(self):
        data, sc, ov = self.fixtures()
        doc, files = BX.build(data, sc, ov); good = BX.write_local(doc, files, BX.OUT)
        with self.assertRaises(ValueError): BX.write_local(doc, dict(files, **{"../evil": next(iter(files.values()))}), BX.OUT)
        self.assertEqual(os.readlink(BX.OUT / "current"), f"releases/{good.name}")
        self.assertFalse(list((BX.OUT / "releases").glob(".*")))


class DeployFailsClosed(TmpBase):
    def test_a_deploy_with_missing_settings_is_refused_before_anything_is_built_or_contacted(self):
        for name in ("CT", "STACK", "TRUST_ROOT"):
            p = patch.object(BX, name, ""); p.start(); self.addCleanup(p.stop)
        calls = []
        with patch.object(BX, "build", side_effect=lambda *a, **k: calls.append("build")), \
                patch.object(BX.bench_transport, "run_deploy", side_effect=lambda *a, **k: calls.append("deploy")):
            for dry in (True, False):
                with self.assertRaises(BX.Refused) as cm: BX.run(deploy_too=True, dry_run=dry, log=lambda *_: None)
                self.assertIn("BENCH_DEPLOY_CT", str(cm.exception))
        self.assertEqual(calls, [])


class DeployBase(TmpBase):
    def setUp(self):
        super().setUp(); t = self.t
        self.stack = t / "deploy-host/srv/stacks/bench"; self.stack.mkdir(parents=True); (self.stack / "html").mkdir()
        (self.stack / "compose.yaml").write_text("services:\n  bench:\n    image: nginx:1.27-alpine\n    volumes:\n      - ./html:/usr/share/nginx/html:ro\n")
        os.umask(0o022)
        for d in (t / "deploy-host/srv", t / "deploy-host/srv/stacks", self.stack): d.chmod(0o755)  # like the deploy host: root-owned (here: our uid), 755
        for name, val in (("CT", "999"), ("STACK", str(self.stack)), ("WWW", str(self.stack / "www")), ("TRUST_ROOT", str(t / "deploy-host/srv")),
                          ("OWNER_UID", os.getuid())):
            p = patch.object(BX, name, val); p.start(); self.addCleanup(p.stop)
        bin_ = t / "bin"; bin_.mkdir(); (bin_ / "pct").write_text(FAKE_PCT); (bin_ / "pct").chmod(0o755)
        self.env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}")
        self.app = t / "app"; (self.app / "_framework").mkdir(parents=True)
        (self.app / "index.html").write_text("<html>app</html>"); (self.app / "_framework/x.wasm").write_bytes(b"wasm " + BX.APP_PROD_MARK)  # fix 5: production build identity
        (self.app / "results.json").write_text("{}")  # a stray copy in the app dir is never deployed
        self.calls = []
        data, sc, ov = self.fixtures(); self.data, self.sc, self.ov = data, sc, ov

    def runner(self, script, timeout=170):
        self.calls.append(script)
        r = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, env=self.env, timeout=60)
        return r.stdout, r.stderr

    def release(self, now="2026-12-11T12:00:00Z"):
        doc, files = BX.build(self.data, self.sc, self.ov, now=now)
        return BX.write_local(doc, files, BX.OUT)

    def deploy(self, rel, dry=False):
        buf = io.StringIO()
        with redirect_stdout(buf): rc = BX.deploy(rel, self.runner, dry, app=self.app)
        return rc, buf.getvalue()

    def site(self):
        cur = self.stack / "www/current"
        return {p.relative_to(cur).as_posix(): sha(p.read_bytes()) for p in sorted(cur.rglob("*")) if p.is_file()}


class Deploy(DeployBase):
    def test_dry_run_lists_read_only_and_writes_the_plan_locally(self):
        rel = self.release()
        before = sorted(str(p) for p in self.stack.rglob("*"))
        rc, out = self.deploy(rel, dry=True)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.calls), 1)                                        # only the listing ran
        self.assertNotRegex(self.calls[0].replace("2>/dev/null", ""), r"\b(mkdir|mv|rm|ln|cp|chmod|chown|tee)\b|>")  # and it only reads
        self.assertEqual(sorted(str(p) for p in self.stack.rglob("*")), before)    # nothing written on "the deploy host"
        plan = json.loads((BX.DEPLOY_DIR / "plan.json").read_text())
        self.assertEqual(plan["counts"]["add"], len(BX.site_manifest(rel, self.app))); self.assertEqual(plan["steps"][-1], ["add", "results.json"])
        self.assertTrue((BX.DEPLOY_DIR / "compose.yaml").read_text().count("./www:/srv/www:ro"))
        self.assertIn("root   /srv/www/current;", (BX.DEPLOY_DIR / "nginx.conf").read_text())
        for f in BX.DEPLOY_DIR.glob("script-*.sh"): self.assertNotRegex(f.read_text(), r"<<'B64'\n(?!<payload>)")
        self.assertIn("www/current=missing", out)

    def test_first_deploy_builds_the_site_and_swaps_the_symlink(self):
        rel = self.release()
        rc, out = self.deploy(rel)
        self.assertEqual(rc, 0, out)
        want = {p: s for p, (s, _) in BX.site_manifest(rel, self.app).items()}
        self.assertEqual(self.site(), want)
        self.assertEqual(os.readlink(self.stack / "www/current"), f"releases/{rel.name}")
        self.assertEqual(json.loads((self.stack / "www/current/results.json").read_text())["generated_at"], "2026-12-11T12:00:00Z")
        self.assertTrue((self.stack / "html").is_dir())  # the old html/ dir is left alone

    def test_second_deploy_pushes_only_changes_and_never_writes_through_a_hard_link(self):
        r1 = self.release(); self.assertEqual(self.deploy(r1)[0], 0)
        old_png = self.stack / f"www/releases/{r1.name}/showcase/qwen/landing-desktop.png"; old_bytes = old_png.read_bytes()
        new = self.cache(b"recaptured png", "desktop.png")
        self.sc["models"]["qwen"]["showcase"]["pieces"]["landing"]["files"]["desktop.png"] = new
        r2 = self.release("2026-12-11T13:00:00Z"); n = len(self.calls)
        rc, out = self.deploy(r2)
        self.assertEqual(rc, 0, out)
        self.assertIn("0 add, 2 replace", out)
        moved = re.findall(r"mv -f -T \.bx-[0-9a-f]+ (\S+) &&", "".join(self.calls[n:]))
        self.assertEqual(moved, ["showcase/qwen/landing-desktop.png", "results.json"])  # only the changes were pushed, results.json last  # results.json + the changed png; everything else is a hard link
        self.assertEqual(old_png.read_bytes(), old_bytes)  # the old release's file is untouched (the new one got a new inode)
        self.assertEqual((self.stack / "www/current/showcase/qwen/landing-desktop.png").read_bytes(), b"recaptured png")
        a = (self.stack / f"www/releases/{r1.name}/_framework/x.wasm").stat(); b = (self.stack / f"www/releases/{r2.name}/_framework/x.wasm").stat()
        self.assertEqual(a.st_ino, b.st_ino)  # unchanged files are shared hard links

    def test_a_dropped_file_disappears_from_the_new_release_only(self):
        r1 = self.release(); self.assertEqual(self.deploy(r1)[0], 0)
        self.sc["models"]["qwen"]["showcase"]["pieces"]["landing"]["files"].pop("phone.png")
        r2 = self.release("2026-12-11T13:00:00Z")
        rc, out = self.deploy(r2); self.assertEqual(rc, 0, out)
        self.assertNotIn("showcase/qwen/landing-phone.png", self.site())
        self.assertTrue((self.stack / f"www/releases/{r1.name}/showcase/qwen/landing-phone.png").is_file())

    def test_a_failed_verify_keeps_the_last_good_release(self):
        r1 = self.release(); self.assertEqual(self.deploy(r1)[0], 0)
        r2 = self.release("2026-12-11T13:00:00Z")
        real = self.runner
        def corrupt(script, timeout=170):  # the push lands, then something rewrites results.json before the check
            out = real(script, timeout)
            if "BX_PREPARED" not in script and "sha256sum -c --quiet" in script and "current.new" in script:
                return out
            if "mv -f -T" in script:
                p = self.stack / f"www/releases/{r2.name}.part/results.json"
                if p.exists(): p.write_text("tampered")
            return out
        buf = io.StringIO()
        with redirect_stdout(buf): rc = BX.deploy(r2, corrupt, False, app=self.app)
        self.assertEqual(rc, 5, buf.getvalue()); self.assertIn("last good release kept", buf.getvalue())
        self.assertEqual(os.readlink(self.stack / "www/current"), f"releases/{r1.name}")

    def test_keeps_the_last_three_releases(self):
        names = []
        for i in range(5):
            r = self.release(f"2026-12-11T1{i}:00:00Z"); names.append(r.name); self.assertEqual(self.deploy(r)[0], 0)
        self.assertEqual(sorted(p.name for p in (self.stack / "www/releases").iterdir()), names[-3:])

    def test_bad_paths_are_refused(self):
        with self.assertRaises(BX.Refused): BX._q("../x")
        with self.assertRaises(BX.Refused): BX._q("a b")
        with self.assertRaises(BX.Refused): BX._q("a/./b")
        with self.assertRaises(BX.Refused): BX._q(".hidden")
        self.assertEqual(BX._q("_framework/dotnet.native.wasm"), "_framework/dotnet.native.wasm")
        with self.assertRaises(BX.Refused): BX.site_manifest(self.t / "nope", self.t / "noapp")


class Rule3ExportClaim(TmpBase):
    """S1/S2: a verdict is a claim, and a Rule 3 gate cannot survive a stripped verdict."""

    def _runs(self):
        import prime2k_gate as G
        runs = Path(self.t) / "prime2k-runs.json"
        runs.write_text(json.dumps({"qwen": {"run": "answer-run", "graded": ["graded-run"]}}), encoding="utf-8")
        previous = BX.PRIME2K_RUNS
        BX.PRIME2K_RUNS = runs
        self.addCleanup(setattr, BX, "PRIME2K_RUNS", previous)
        return G

    def test_a_verdict_only_object_is_a_claim_and_the_export_is_refused(self):
        self.assertTrue(BX.prime2k_claimed({"verdict": None}))
        self.assertTrue(BX.prime2k_claimed({"verdict": {"overall": "fail"}}))
        self.assertFalse(BX.prime2k_claimed({}))
        self.assertFalse(BX.prime2k_claimed({"status": "pending"}))
        data, sc, ov = self.fixtures()
        ov["models"]["qwen"]["prime2k"] = {"verdict": None}
        with self.assertRaises(BX.Refused) as cm:
            BX.build(data, sc, ov, now="2026-12-16T22:00:00Z", memory={})
        self.assertIn("qwen: claimed prime2k has no gate", str(cm.exception))

    def test_strip_and_rehash_of_a_rule3_gate_is_refused_and_legacy_records_stay_valid(self):
        G = self._runs()
        exclusion = [{"class": "HumanEval+", "case": "HE-032", "cause": "known bad test"}]
        prime = {
            "status": "done", "overall_pct": 90,
            "verdict": {"rule": "ray-20261216-prime2k-pass-fail-3", "overall": "fail"},
            "exclusions": exclusion,
            "gate": {"passed": True, "rule": "ray-20261216-prime2k-pass-fail-3", "run": "answer-run",
                     "graded": "graded-run", "checked_at": "t", "report_sha256": "h", "excluded": 1},
        }
        prime["gate"]["scores_sha256"] = G.scores_sha256(prime)
        self.assertEqual(BX.prime2k_problems("qwen", prime), [])
        stripped = json.loads(json.dumps(prime))
        stripped.pop("verdict")
        stripped["gate"]["scores_sha256"] = G.scores_sha256(stripped)
        problems = BX.prime2k_problems("qwen", stripped)
        self.assertIn("qwen: gate.rule set but verdict missing", problems)
        self.assertFalse(any("scores changed since the gate" in p for p in problems))
        nulled = json.loads(json.dumps(prime))
        nulled["verdict"] = None
        nulled["gate"]["scores_sha256"] = G.scores_sha256(nulled)
        self.assertIn("qwen: gate.rule set but verdict missing", BX.prime2k_problems("qwen", nulled))
        legacy = json.loads(json.dumps(stripped))
        legacy["gate"].pop("rule")
        legacy["gate"]["scores_sha256"] = G.scores_sha256(legacy)
        self.assertEqual(BX.prime2k_problems("qwen", legacy), [])


if __name__ == "__main__":
    unittest.main()
