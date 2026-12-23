"""Fix round 1 : showcase files of every status, the run lock and isolated
deploy steps, keeping last good files, the interrupted swap, the warning <details>, the overlay, the deploy host path confinement (the real
shell scripts against hostile temp trees through a fake `pct`) and the bench nginx conf (a real nginx on 127.0.0.1)."""
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import bench_export as BX
import benchrun
import c1k_showcase as SC
import choice1k
from test_bench_export import DeployBase, TmpBase, sha
from test_choice1k import RUN
from test_choice1k_showcase import PAGE, PNG, SBase, entry

HERE = Path(__file__).resolve().parent


# ---------- C3 + C9: every status publishes what it has; a warning wraps all piece output ----------
class EveryStatus(SBase):
    def put(self, status, files, key="crq4", **over):
        e = entry(files, status=status, **over)
        self.put_sc(RUN[key], {"landing": e}, files={"landing": files}); self.fetch()
        return SC.load()["models"][key]["showcase"]["pieces"]["landing"]

    def test_unfinished_piece_publishes_its_screenshots_without_a_page(self):
        files = {"desktop.png": PNG, "desktop-thumb.jpg": b"dt"}
        e = self.put("unfinished", files)
        a = SC.all_assets()["crq4"]["landing"]
        self.assertEqual(sorted(a), ["desktop-thumb.jpg", "desktop.png"])  # was: None (status not ok, no page.html)
        h = SC.piece_html("crq4", "X", "landing", "Landing page", e, a)
        self.assertIn("not finished yet", h); self.assertIn(a["desktop-thumb.jpg"][0], h); self.assertIn(a["desktop.png"][0], h)
        self.assertNotIn("View page", h)  # no page.html: no view link

    def test_no_output_piece_with_a_poster_and_a_page_shows_both(self):
        files = {"poster.jpg": b"poster", "page.html": PAGE}
        e = self.put("no_output", files, reason="cut_off")
        a = SC.all_assets()["crq4"]["landing"]
        h = SC.piece_html("crq4", "X", "landing", "Landing page", e, a)
        self.assertIn("no output: cut off at the length limit", h); self.assertIn(a["poster.jpg"][0], h)
        self.assertNotIn("View page", h); self.assertNotIn("page.html", a)  # S1 (fix round 2): the page is never shown or published

    def test_files_not_cached_yet_are_named_as_pending_and_the_rest_show(self):
        files = {"desktop.png": PNG, "desktop-thumb.jpg": b"dt"}
        e = self.put("ok", files)
        e = json.loads(json.dumps(e)); e["files"]["phone.png"] = {"sha256": "f" * 64, "bytes": 5}
        a = SC.piece_assets("crq4", "X", "landing", "Landing page", e)
        h = SC.piece_html("crq4", "X", "landing", "Landing page", e, a)
        self.assertIn("pending fetch: phone.png", h); self.assertIn(a["desktop.png"][0], h)

    def test_warning_wraps_every_piece_output_including_console_text_and_urls(self):
        files = {"page.html": PAGE, "desktop.png": PNG, "desktop-thumb.jpg": b"dt"}
        e = self.put("ok", files)
        h = SC.piece_html("crq4", "X", "landing", "Landing page", e, SC.all_assets()["crq4"]["landing"], "Flashing images")
        head, rest = h.split("<details", 1)
        self.assertIn("<figcaption>Landing page</figcaption>", head)  # the title stays visible
        for x in ("First console errors", "Blocked requests", "c1k-sct", "console error"):  # S1 (fix round 2): no "View page" any more
            self.assertNotIn(x, head); self.assertIn(x, rest.split("</details>")[0])  # C9: was outside the <details>
        self.assertTrue(h.endswith("</details></figure>"))

    def test_bench_export_lists_images_for_every_status(self):
        files = {"desktop.png": PNG, "desktop-thumb.jpg": b"dt"}
        self.put("unfinished", files)
        pieces, fs = BX.showcase_entries("crq4", SC.load()["models"]["crq4"], {})
        self.assertEqual(pieces[0]["status"], "unfinished")
        self.assertEqual(sorted(pieces[0]["images"]), ["desktop", "desktop-thumb"])  # was: {} for any status but ok
        self.assertEqual(len(fs), 2)


# ---------- C7 + C10: keep the last good files; a bad overlay fails the export ----------
class KeepLastGood(TmpBase):
    def test_changed_sha_with_a_failed_fetch_keeps_the_previous_file(self):
        data, sc, ov = self.fixtures()
        d1, f1 = BX.build(data, sc, ov, now="2026-12-11T12:00:00Z"); r1 = BX.write_local(d1, f1, BX.OUT)
        old = (r1 / "showcase/qwen/landing-desktop.png").read_bytes()
        sc["models"]["qwen"]["showcase"]["pieces"]["landing"]["files"]["desktop.png"] = {"sha256": "e" * 64, "bytes": 9}  # new sha, never fetched
        logs = []
        d2, f2 = BX.build(data, sc, ov, now="2026-12-11T13:00:00Z", prev=BX.prev_release(BX.OUT), log=logs.append)
        r2 = BX.write_local(d2, f2, BX.OUT)
        p = d2["models"][0]["showcase"][0]
        self.assertEqual(p["images"]["desktop"], "showcase/qwen/landing-desktop.png")  # was: dropped from the release
        self.assertEqual((r2 / "showcase/qwen/landing-desktop.png").read_bytes(), old)
        self.assertTrue(any("previous release's file stays" in x for x in logs), logs)
        # once the new file is cached, it replaces the old one
        new = self.cache(b"new png", "desktop.png"); sc["models"]["qwen"]["showcase"]["pieces"]["landing"]["files"]["desktop.png"] = new
        d3, f3 = BX.build(data, sc, ov, prev=BX.prev_release(BX.OUT)); r3 = BX.write_local(d3, f3, BX.OUT)
        self.assertEqual((r3 / "showcase/qwen/landing-desktop.png").read_bytes(), b"new png")
        # a file the benchmark host no longer lists is dropped (not kept forever)
        sc["models"]["qwen"]["showcase"]["pieces"]["landing"]["files"].pop("desktop.png")
        d4, _ = BX.build(data, sc, ov, prev=BX.prev_release(BX.OUT))
        self.assertNotIn("desktop", d4["models"][0]["showcase"][0]["images"])

    def test_missing_or_malformed_overlay_fails_and_keeps_the_last_good_release(self):
        data, sc, ov = self.fixtures()
        d1, f1 = BX.build(data, sc, ov); r1 = BX.write_local(d1, f1, BX.OUT)
        for content in (None, "{not json", json.dumps([1]), json.dumps({"schema": "bench-overlay-1", "hardware": {}, "benchmarks": {}}),
                        json.dumps(dict(ov, hardware="x"))):
            if content is None:
                if BX.OVERLAY.exists(): BX.OVERLAY.unlink()
            else: BX.OVERLAY.write_text(content)
            with self.assertRaises(BX.OverlayError): BX.load_overlay(BX.OVERLAY)
            with patch.object(choice1k, "load", return_value=data), patch.object(SC, "load", return_value=sc):
                logs = []
                rc = benchrun.bench(False, log=logs.append)  # the export step: logged, never raises
            self.assertEqual(rc, 3); self.assertIn("BENCH EXPORT FAILED OverlayError", logs[0])
            self.assertEqual(os.readlink(BX.OUT / "current"), f"releases/{r1.name}")  # was: published with erased metadata
        BX.OVERLAY.write_text(json.dumps(ov)); self.assertEqual(BX.load_overlay(BX.OVERLAY)["hardware"], {"chip": "X"})


# ---------- C5: every step after the page build is isolated ----------


# ---------- C6: one lock around the whole run ----------
HOLD = "import benchrun, sys, time; l = benchrun.acquire(sys.argv[1]); print('held', flush=True); time.sleep(float(sys.argv[2]))"


class RunLock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.lock = Path(self.tmp.name) / "run.lock"
        p = patch.object(benchrun, "RUN_LOCK", self.lock); p.start(); self.addCleanup(p.stop)
        self.env = dict(os.environ, BENCHTAB_RUN_LOCK=str(self.lock)); self.env.pop(benchrun.FD_ENV, None)

    def holder(self, secs=20):
        p = subprocess.Popen([sys.executable, "-B", "-c", HOLD, str(self.lock), str(secs)], cwd=HERE, stdout=subprocess.PIPE, text=True, env=self.env)
        self.assertEqual(p.stdout.readline().strip(), "held"); self.addCleanup(p.kill); return p

    def test_second_run_is_refused_while_the_first_holds_the_lock(self):
        self.holder()
        with self.assertRaises(benchrun.Busy): benchrun.acquire()

    def test_every_entry_point_refuses_while_a_run_holds_the_lock(self):
        self.holder()
        for argv, mod in ((["bench_export.py"], "bench_export"), (["choice1k.py", "--fetch"], "choice1k")):
            r = subprocess.run([sys.executable, "-B", *argv], cwd=HERE, capture_output=True, text=True, timeout=60, env=self.env)
            self.assertEqual(r.returncode, 6, (mod, r.stdout, r.stderr)); self.assertIn("another benchtab run holds", r.stdout, mod)

    def test_a_child_of_the_holder_runs_under_its_lock_and_an_unrelated_fd_does_not(self):
        lk = benchrun.acquire(); self.addCleanup(lk.close)
        kw = benchrun.child(lk); kw["env"]["BENCHTAB_RUN_LOCK"] = str(self.lock)
        r = subprocess.run([sys.executable, "-B", "-c", "import benchrun; benchrun.acquire(); print('child ok')"], cwd=HERE, capture_output=True,
                           text=True, timeout=30, **kw)
        self.assertIn("child ok", r.stdout, r.stderr)
        with tempfile.TemporaryFile() as other:
            env = dict(self.env, **{benchrun.FD_ENV: str(other.fileno())})
            r = subprocess.run([sys.executable, "-B", "-c", "import benchrun\ntry: benchrun.acquire(); print('took it')\nexcept benchrun.Busy: print('busy')"],
                               cwd=HERE, capture_output=True, text=True, timeout=30, env=env, pass_fds=(other.fileno(),))
            self.assertIn("busy", r.stdout, r.stderr)


# ---------- C8 + S2: the deploy host scripts against hostile trees ----------
class Confinement(DeployBase):
    def www(self): return self.stack / "www"

    def first(self):
        r1 = self.release(); rc, out = self.deploy(r1); self.assertEqual(rc, 0, out); return r1

    def assert_refused(self, rc, out, what):
        self.assertEqual(rc, 4, out); self.assertRegex(out, r"REFUSED|UNSAFE"); self.assertIn(what, out)

    def both(self, rel, listing, guard):
        """S2 has two layers: the read-only listing refuses before any write (listing text), and the guard on the deploy host refuses on its
        own when the listing check is bypassed (as if the tree changed after the listing; guard text)."""
        rc, out = self.deploy(rel); self.assert_refused(rc, out, listing)
        with patch.object(BX, "safety_findings", return_value=[]):
            rc, out = self.deploy(rel)
        self.assert_refused(rc, out, guard); self.assertIn("REFUSED by the deploy container guard", out)

    def test_stale_current_new_from_an_interrupted_swap_is_recovered(self):
        r1 = self.first()
        os.symlink("releases/nowhere", self.www() / "current.new")  # left by a swap that died between ln and mv
        r2 = self.release("2026-12-11T13:00:00Z"); rc, out = self.deploy(r2)
        self.assertEqual(rc, 0, out); self.assertIn("removed a stale current.new", out); self.assertIn("bench swap done", out)
        self.assertEqual(os.readlink(self.www() / "current"), f"releases/{r2.name}")  # was: every later run failed at ln -s

    def test_a_stale_current_new_that_is_not_a_link_is_refused(self):
        r1 = self.first(); (self.www() / "current.new").mkdir(mode=0o755)
        r2 = self.release("2026-12-11T13:00:00Z"); rc, out = self.deploy(r2)
        self.assert_refused(rc, out, "current.new is not a symlink")
        self.assertEqual(os.readlink(self.www() / "current"), f"releases/{r1.name}")

    def test_prune_failure_is_reported_apart_from_the_swap(self):
        names = []
        for i in range(3):
            r = self.release(f"2026-12-11T1{i}:00:00Z"); names.append(r.name); self.assertEqual(self.deploy(r)[0], 0)
        locked = self.www() / "releases" / names[0] / "_framework"; locked.chmod(0o555); self.addCleanup(locked.chmod, 0o755)
        r = self.release("2026-12-11T15:00:00Z"); rc, out = self.deploy(r)
        self.assertEqual(rc, 0, out); self.assertIn("bench swap done", out); self.assertIn("bench prune FAILED", out)
        self.assertEqual(os.readlink(self.www() / "current"), f"releases/{r.name}")

    def test_current_pointing_outside_is_refused_and_nothing_is_written_there(self):
        r1 = self.first()
        outside = self.t / "outside"; outside.mkdir(mode=0o755); (outside / "keep.txt").write_text("x")
        for target in (str(outside), "releases/../../../outside", f"releases/{r1.name}/../../.."):
            cur = self.www() / "current"; cur.unlink(); os.symlink(target, cur)
            r2 = self.release("2026-12-11T13:00:00Z")
            self.both(r2, "www/current is symlink", "current points to")
            self.assertEqual(sorted(p.name for p in outside.iterdir()), ["keep.txt"])

    def test_releases_as_a_symlink_is_refused(self):
        self.first()
        outside = self.t / "outside"; outside.mkdir(mode=0o755)
        rel = self.www() / "releases"; real = self.www() / "releases.real"; rel.rename(real); os.symlink(outside, rel)
        r2 = self.release("2026-12-11T13:00:00Z")
        self.both(r2, "is a symbolic link", "is not a real directory"); self.assertEqual(list(outside.iterdir()), [])

    def test_symlink_or_fifo_inside_the_current_release_is_refused(self):
        r1 = self.first()
        cur = self.www() / "releases" / r1.name
        os.symlink("/etc/hostname", cur / "showcase" / "evil.png")
        r2 = self.release("2026-12-11T13:00:00Z")
        self.both(r2, "not a regular file/directory", "is a symlink/special file"); (cur / "showcase" / "evil.png").unlink()
        os.mkfifo(cur / "fifo")
        self.both(r2, "./fifo", "fifo")

    def test_group_writable_ancestor_is_refused_and_the_dry_run_says_so(self):
        self.first(); self.stack.chmod(0o775); self.addCleanup(self.stack.chmod, 0o755)
        r2 = self.release("2026-12-11T13:00:00Z")
        rc, out = self.deploy(r2, dry=True)
        self.assertEqual(rc, 0, out); self.assertIn("BENCH DEPLOY UNSAFE", out); self.assertIn("a real deploy would REFUSE", out)
        self.assertIn("group/other writable", json.dumps(json.loads((BX.DEPLOY_DIR / "plan.json").read_text())["safety_findings"]))
        self.both(r2, "group/other writable", "group/other writable")

    def test_guard_on_the_deploy_host_catches_what_the_listing_did_not_see(self):
        r1 = self.first(); r2 = self.release("2026-12-11T13:00:00Z")
        real = self.runner
        def racing(script, timeout=170):  # an ancestor changes after the read-only listing
            if "BX_PREPARED" in script or "cp -al" in script: self.stack.chmod(0o777)
            return real(script, timeout)
        self.addCleanup(self.stack.chmod, 0o755)
        buf = io.StringIO()
        with redirect_stdout(buf): rc = BX.deploy(r2, racing, False, app=self.app)
        self.assertEqual(rc, 4, buf.getvalue()); self.assertIn("REFUSED by the deploy container guard", buf.getvalue())
        self.assertEqual(os.readlink(self.www() / "current"), f"releases/{r1.name}")

    def test_release_names_are_checked_before_any_shell_string(self):
        for bad in ("x", "../20261211T120000000000Z", "20261211T120000000000Z;rm -rf /", "20261211T120000000000Z/../x", "20261211T1200Z"):
            for f in (lambda n: BX.prepare_script(n, True), lambda n: BX.push_script(n, []), lambda n: BX.finish_script(n, {}, [])):
                with self.assertRaises(BX.Refused): f(bad)
        self.assertIn("BX_PREPARED 20261211T120000123456Z-2", BX.prepare_script("20261211T120000123456Z-2", False))


# ---------- S3: the bench nginx conf, served by a real nginx ----------
@unittest.skipUnless(Path("/usr/sbin/nginx").exists(), "no nginx binary")
class Nginx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); t = self.t = Path(self.tmp.name)
        stack = t / "stack"; www = stack / "www"
        for name, body in (("A", "release A"), ("B", "release B")):
            r = www / "releases" / name; (r / "sub").mkdir(parents=True); (r / ".git").mkdir()
            (r / "index.html").write_text(body); (r / ".hidden").write_text("secret"); (r / ".git" / "config").write_text("secret")
            (r / "sub" / "file.txt").write_text("ok"); (r / "results.json").write_text("{}")
            os.symlink("/etc/hostname", r / "evil.txt"); os.symlink("sub", r / "linkdir")
        os.symlink("releases/A", www / "current")
        (stack / "compose.yaml").write_text("secret compose")
        with socket.socket() as s: s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]
        conf = BX.compose_files()[1]
        server = (conf.replace("    listen       80;\n    listen  [::]:80;\n", f"    listen       127.0.0.1:{self.port};\n")
                  .replace("/srv/www/current", str(www / "current")))
        self.assertIn(str(www / "current"), server); self.assertIn("disable_symlinks on from=$document_root;", server)
        for d in ("logs", "tmp"): (t / d).mkdir()
        (t / "nginx.conf").write_text(
            f"worker_processes 1; pid {t}/nginx.pid; error_log {t}/logs/error.log; events {{}}\n"
            f"http {{ access_log off; client_body_temp_path {t}/tmp/cb; proxy_temp_path {t}/tmp/p; fastcgi_temp_path {t}/tmp/f; "
            f"uwsgi_temp_path {t}/tmp/u; scgi_temp_path {t}/tmp/s;\n{server}\n}}\n")
        self.p = subprocess.Popen(["/usr/sbin/nginx", "-p", str(t), "-c", str(t / "nginx.conf"), "-g", "daemon off;"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop)
        for _ in range(50):
            try: socket.create_connection(("127.0.0.1", self.port), 0.2).close(); break
            except OSError: time.sleep(0.1)
        self.www = www

    def stop(self):
        self.p.terminate()
        try: self.p.wait(5)
        except subprocess.TimeoutExpired: self.p.kill()

    def get(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as r: return r.status, r.read().decode()
        except urllib.error.HTTPError as e: return e.code, ""

    def test_dotfiles_listing_symlinks_and_stack_files_are_never_served(self):
        self.assertEqual(self.get("/"), (200, "release A"))  # www/current (a symlink) is the root and is followed
        self.assertEqual(self.get("/sub/file.txt"), (200, "ok"))
        for path in ("/.hidden", "/.git/config", "/sub/.hidden", "/.git/"):
            self.assertEqual(self.get(path)[0], 403, path)  # dotfiles: denied (was: served)
        self.assertEqual(self.get("/sub/")[0], 403)          # no directory listing
        self.assertIn(self.get("/evil.txt")[0], (403, 404))  # a symlink below the root is not followed
        self.assertIn(self.get("/linkdir/file.txt")[0], (403, 404))
        for path in ("/compose.yaml", "/../compose.yaml", "/%2e%2e/compose.yaml", "/nginx.conf"):
            self.assertIn(self.get(path)[0], (400, 403, 404), path)
        tmp = self.www / "current.new"; os.symlink("releases/B", tmp); os.replace(tmp, self.www / "current")
        self.assertEqual(self.get("/"), (200, "release B"))  # the atomic swap is picked up per request


if __name__ == "__main__":
    unittest.main()
