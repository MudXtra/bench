"""Defensive checks on the settings that steer a deploy and a refresh. Fixture inputs only: every value here is made up, nothing
contacts a machine, and the only "wrapper" is a throwaway local script in a temp folder.

  - the trust root, the stack folder, the container id and the owner uid are checked before anything is read, built or written
  - BENCH_DEPLOY_CMD is checked as a command before anything is read, built or written (the default runner only)
  - the private scrub-pattern file is required wherever the default deploy runner is used, including a library call
  - errors never repeat the value they refused, a path or a pattern
  - a nonzero exit from the transport stops the run, whatever markers were printed first
  - BENCH_P2K_EXEC is a plain command, not shell text
"""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bench_export as BX
import bench_scrub
import bench_transport as T
import benchrun
import prime2k_bench_refresh as R
import prime2k_gate as G
import test_support  # noqa: F401  (a throwaway scrub pattern file is set for the whole run)
from test_bench_export import DeployBase, TmpBase


def script(path, body):
    Path(path).write_text("#!/bin/sh\n" + body)
    Path(path).chmod(0o755)
    return str(path)


class Settings(TmpBase):
    """config_problems() on made-up values."""

    GOOD = {"CT": "100", "STACK": "/srv/stacks/example", "TRUST_ROOT": "/srv", "OWNER_UID": 0}

    def check(self, **over):
        vals = dict(self.GOOD, **over)
        vals["WWW"] = str(vals["STACK"]) + "/www"
        with contextlib.ExitStack() as st:
            for k, v in vals.items():
                st.enter_context(patch.object(BX, k, v))
            return BX.config_problems()

    def refused(self, **over):
        with self.assertRaises(BX.Refused) as cm:
            self.check(**over)
        return str(cm.exception)

    def test_good_values_pass(self):
        self.check()
        self.check(OWNER_UID="1000")
        self.check(STACK="/srv")  # the stack may be the trust root itself
        self.check(TRUST_ROOT="/home/user/.work/srv", STACK="/home/user/.work/srv/stacks/example")  # a hidden folder name is not a dot component

    def test_trust_root_must_be_a_normalized_absolute_plain_path_and_not_the_root(self):
        for bad in ("/", "srv", "./srv", "/srv/", "/srv//a", "/srv/./a", "/srv/../a", "/srv/..", "/srv/a b", "/srv/a;b",
                    "/srv/$(id)", "/srv/`id`", "/srv/a'b", '/srv/a"b', "/srv/a\nb", "/srv/a\\b", "/srv/a|b", "/srv/a&b", "/srv/a*", "/srv/~",
                    "/srv/é", "/" + "a/" * 200 + "a"):
            msg = self.refused(TRUST_ROOT=bad, STACK=(bad.rstrip("/") + "/stack") if bad.startswith("/") else "/srv/stacks/example")
            self.assertIn("BENCH_TRUST_ROOT", msg)
            self.assertNotIn(bad.strip("/") or "@@", msg, "the refused value must not be echoed")

    def test_stack_must_be_plain_and_inside_the_trust_root(self):
        for bad in ("stacks/example", "/srv/stacks/../../etc", "/srv/./stacks", "/srv/stacks/", "/srv/stacks/a b", "/srv/st;acks", "/srv/$HOME",
                    "/srv/st'acks", "/srv\nx", "/srvx/stacks", "/other/stacks", "/", "/srv2"):
            msg = self.refused(STACK=bad)
            self.assertIn("BENCH_DEPLOY_STACK", msg)
            self.assertNotIn("stacks/..", msg)

    def test_containment_is_by_whole_folder_names(self):
        self.refused(TRUST_ROOT="/srv/stack", STACK="/srv/stacks/example")

    def test_the_container_id_is_a_strict_positive_decimal(self):
        for bad in ("0", "-1", "+5", "05", "5.0", "1e3", "0x10", "5 ", " 5", "5\n", "١٢", "１２", "", "abc", "5;ls",
                    "1234567890", None, 5, True):
            self.assertIn("BENCH_DEPLOY_CT", self.refused(CT=bad))
        self.check(CT="1"); self.check(CT="999999999")

    def test_the_owner_uid_is_a_nonnegative_decimal(self):
        for bad in ("-1", "+1", "1.5", "abc", "", " 0", "0 ", "00", "007", "١", "1e3", "4294967295", "99999999999", -1, 1.5, True, None):
            self.assertIn("BENCH_OWNER_UID", self.refused(OWNER_UID=bad))
        for good in (0, 1000, "0", "1000", "4294967294"):
            self.check(OWNER_UID=good)

    def test_missing_settings_are_named_without_values(self):
        msg = self.refused(CT="", STACK="", TRUST_ROOT="")
        self.assertIn("BENCH_DEPLOY_CT, BENCH_DEPLOY_STACK, BENCH_TRUST_ROOT", msg)

    def test_a_bad_owner_uid_in_the_environment_does_not_break_the_import(self):
        env = dict(os.environ, BENCH_OWNER_UID="not-a-number")
        r = subprocess.run(["python3", "-B", "-c", "import bench_export as B; print(repr(B.OWNER_UID))"], cwd=str(Path(__file__).parent),
                           env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)


class RefusedBeforeAnything(TmpBase):
    """With one setting wrong, nothing is built, read, written or contacted: not by run(), not by main()."""

    def setUp(self):
        super().setUp()
        self.calls = []
        for name, val in (("CT", "100"), ("STACK", "/srv/stacks/example"), ("WWW", "/srv/stacks/example/www"), ("TRUST_ROOT", "/srv"),
                          ("OWNER_UID", 0)):
            p = patch.object(BX, name, val); p.start(); self.addCleanup(p.stop)
        for name in ("build", "write_local", "prev_release"):
            p = patch.object(BX, name, side_effect=lambda *a, _n=name, **k: self.calls.append(_n)); p.start(); self.addCleanup(p.stop)
        p = patch.object(subprocess, "run", side_effect=lambda *a, **k: self.calls.append("subprocess")); p.start(); self.addCleanup(p.stop)
        self.wrapper = script(self.t / "wrapper.sh", "cat >/dev/null\nexit 0\n")
        env = patch.dict(os.environ, {"BENCH_DEPLOY_CMD": self.wrapper, "BENCH_SCRUB_PATTERNS": test_support.PATTERNS_PATH})
        env.start(); self.addCleanup(env.stop)

    def run_deploy(self, dry, runner=None):
        with self.assertRaises(BX.Refused) as cm:
            BX.run(deploy_too=True, dry_run=dry, runner=runner, log=lambda *_: None)
        self.assertEqual(self.calls, [])
        return str(cm.exception)

    def test_a_bad_setting_stops_a_real_run_and_a_dry_run(self):
        with patch.object(BX, "CT", "0"):
            for dry in (True, False):
                self.assertIn("BENCH_DEPLOY_CT", self.run_deploy(dry, runner=lambda s, t=0: ("", "")))

    def test_the_deploy_command_is_checked_for_the_default_runner(self):
        (self.t / "plain.txt").write_text("x")
        broken = {"unset": None, "empty": "", "blank": "   ", "unbalanced quote": "'wrapper", "missing file": str(self.t / "nope.sh"),
                  "not executable": str(self.t / "plain.txt")}
        for label, value in broken.items():
            env = {k: v for k, v in os.environ.items() if k != "BENCH_DEPLOY_CMD"}
            if value is not None:
                env["BENCH_DEPLOY_CMD"] = value
            with patch.dict(os.environ, env, clear=True):
                for dry in (True, False):
                    msg = self.run_deploy(dry)
                    self.assertIn("BENCH_DEPLOY_CMD", msg, label)
                    self.assertNotIn(str(self.t), msg, "no path in the message")

    def test_an_injected_runner_needs_no_deploy_command(self):
        env = {k: v for k, v in os.environ.items() if k != "BENCH_DEPLOY_CMD"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeError):
                with patch.object(BX, "build", side_effect=RuntimeError("stop")):
                    BX.run(deploy_too=True, dry_run=True, runner=lambda s, t=0: ("", ""), log=lambda *_: None)

    def test_the_scrub_configuration_is_needed_before_the_default_runner_is_used(self):
        for dry in (True, False):
            with patch.dict(os.environ):
                os.environ.pop("BENCH_SCRUB_PATTERNS")
                self.assertIn("BENCH_SCRUB_PATTERNS", self.run_deploy(dry))
            p = self.t / "bad.json"; p.write_text("{not json")
            with patch.dict(os.environ, {"BENCH_SCRUB_PATTERNS": str(p)}):
                self.assertNotIn(str(self.t), self.run_deploy(dry))

    def test_the_default_runner_refuses_a_library_caller_without_scrub_config(self):
        with patch.dict(os.environ):
            os.environ.pop("BENCH_SCRUB_PATTERNS")
            with self.assertRaises(bench_scrub.ScrubConfigError):
                T.run_deploy("echo hi\n")
        with patch.dict(os.environ):
            os.environ.pop("BENCH_DEPLOY_CMD")
            with self.assertRaises(T.NotConfigured):
                T.run_deploy("echo hi\n")
        self.assertEqual(self.calls, [])

    def test_the_command_line_stops_before_it_takes_the_run_lock(self):
        lock = self.t / "state" / "run.lock"
        with patch.object(benchrun, "RUN_LOCK", lock), patch.object(BX, "CT", ""):
            for args in (["--deploy"], ["--deploy", "--dry-run"]):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(BX.main(args), 4)
                self.assertIn("BENCH DEPLOY REFUSED", buf.getvalue())
        self.assertFalse(lock.parent.exists(), "the refusal must not create the state folder or the lock")
        self.assertEqual(self.calls, [])


class ScrubMessages(unittest.TestCase):
    """Errors that reach a log say what is wrong, never the path or a pattern."""

    def test_no_path_and_no_pattern_in_any_message(self):
        with tempfile.TemporaryDirectory(prefix="needle-folder-") as d:
            ok = bench_scrub.SCHEMA
            cases = {"missing": None, "not json": "{needle-pattern", "wrong schema": json.dumps({"schema": "needle-pattern"}),
                     "bad regex": json.dumps({"schema": ok, "asset": [{"name": "needle-name", "pattern": "needle-pattern("}], "prose": []}),
                     "bad shape": json.dumps({"schema": ok, "asset": [{"name": "needle-name"}], "prose": []}),
                     "bad list": json.dumps({"schema": ok, "asset": "needle-pattern", "prose": []})}
            for label, body in cases.items():
                p = Path(d) / f"{label.replace(' ', '-')}.json"
                if body is not None:
                    p.write_text(body)
                with self.assertRaises(bench_scrub.ScrubConfigError) as cm:
                    bench_scrub.load_patterns(str(p))
                msg = str(cm.exception)
                self.assertNotIn("needle", msg, label)
                self.assertNotIn(d, msg, label)

    def test_a_pattern_that_cannot_be_compiled_for_any_reason_is_a_config_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "p.json"
            p.write_text(json.dumps({"schema": bench_scrub.SCHEMA, "asset": [{"name": "n", "pattern": "(" * 5000}], "prose": []}))
            with self.assertRaises(bench_scrub.ScrubConfigError):
                bench_scrub.load_patterns(str(p))


class TransportStatus(DeployBase):
    """A wrapper that exits nonzero stops the deploy, even after it printed a success marker."""

    def setUp(self):
        super().setUp()
        self.count = self.t / "count"; self.count.write_text("0")
        self.mode = self.t / "mode"; self.mode.write_text("")
        self.stop = self.t / "stop_at"; self.stop.write_text("99")
        self.real = script(self.t / "wrapper.sh", f"""n=$(cat {self.count}); n=$((n+1)); echo $n > {self.count}
out=$(PATH={self.t}/bin:$PATH bash -s)
rc=$?
printf '%s\\n' "$out"
if [ "$n" = "$(cat {self.stop})" ]; then
  case "$(cat {self.mode})" in unsafe) echo "BX_UNSAFE made-up finding"; exit 7;; *) exit 3;; esac
fi
exit $rc
""")
        env = patch.dict(os.environ, {"BENCH_DEPLOY_CMD": self.real, "BENCH_SCRUB_PATTERNS": test_support.PATTERNS_PATH})
        env.start(); self.addCleanup(env.stop)

    def deploy_with_wrapper(self, rel, stop_at, mode="fail"):
        self.stop.write_text(str(stop_at)); self.mode.write_text(mode)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = BX.deploy(rel, None, False, app=self.app)
        return rc, buf.getvalue()

    def test_the_default_runner_raises_with_the_exit_status(self):
        self.stop.write_text("1")
        with self.assertRaises(T.TransportFailed) as cm:
            T.run_deploy("echo BX_PREPARED made-up\n")
        self.assertEqual(cm.exception.status, 3)
        self.assertIn("BX_PREPARED made-up", cm.exception.stdout)

    def test_a_failure_after_the_prepare_marker_does_not_continue(self):
        rel = self.release()
        rc, out = self.deploy_with_wrapper(rel, stop_at=2)  # call 1 lists; call 2 prepares, prints BX_PREPARED, then the wrapper exits 3
        self.assertEqual(rc, 5, out)
        self.assertEqual(self.count.read_text().strip(), "2", "no push or swap script may run after the failed prepare")
        self.assertIn("transport", out.lower())
        self.assertFalse((self.stack / "www/current").exists())

    def test_a_failed_listing_is_refused_not_treated_as_an_empty_site(self):
        rel = self.release()
        with self.assertRaises(BX.Refused):
            self.deploy_with_wrapper(rel, stop_at=1)
        self.assertEqual(self.count.read_text().strip(), "1")

    def test_a_guard_refusal_keeps_its_own_exit_code(self):
        rel = self.release()
        rc, out = self.deploy_with_wrapper(rel, stop_at=2, mode="unsafe")
        self.assertEqual(rc, 4, out)
        self.assertIn("REFUSED", out)
        self.assertEqual(self.count.read_text().strip(), "2")

    def test_a_clean_run_through_the_wrapper_still_deploys(self):
        rel = self.release()
        rc, out = self.deploy_with_wrapper(rel, stop_at=99)
        self.assertEqual(rc, 0, out)
        self.assertEqual(os.readlink(self.stack / "www/current"), f"releases/{rel.name}")


def refresh_env(**over):
    env = {k: v for k, v in os.environ.items() if not k.startswith("BENCH_")}
    env.update(RefreshSettings.ENV); env.update(over)
    return patch.dict(os.environ, env, clear=True)


class RefreshSettings(unittest.TestCase):
    ENV = {"BENCH_REFRESH_KEY": "example", "BENCH_REFRESH_RUN": "example-run", "BENCH_REFRESH_TOTAL": "100",
           "BENCH_P2K_RUN_UNIT": "example-run.service", "BENCH_P2K_FOLLOW_UNIT": "example-follow.service", "BENCH_P2K_EXEC": "p2k"}

    def test_the_command_is_a_plain_command(self):
        with refresh_env():
            self.assertEqual(R.settings()[5], "p2k")
        with refresh_env(BENCH_P2K_EXEC="docker exec --user someone example-container p2k"):
            self.assertEqual(R.settings()[5], "docker exec --user someone example-container p2k")
        for bad in ("p2k; touch x", "p2k && x", "p2k | x", "$(x)", "`x`", "p2k > f", "p2k 'a'", 'p2k "a"', "p2k\nx", "p2k\\x", "  ", "p2k  x",
                    "-x", "p2k #x"):
            with refresh_env(BENCH_P2K_EXEC=bad):
                with self.assertRaises(SystemExit) as cm:
                    R.settings()
                self.assertNotIn(bad.strip() or "@@", str(cm.exception))

    def test_the_gate_checks_the_same_command_before_it_builds_a_script(self):
        with patch.object(G, "P2K", "p2k; touch x"), patch.object(T, "run_remote", side_effect=AssertionError("must not run")):
            for fn in (lambda: G.live_fetch("example-run", "example-run"), lambda: G.read_status_lines("example-run")):
                with self.assertRaises(ValueError):
                    fn()

    def test_the_settings_are_checked_before_any_read(self):
        for name, bad in (("BENCH_REFRESH_TOTAL", "0"), ("BENCH_REFRESH_TOTAL", "1.5"), ("BENCH_REFRESH_TOTAL", "-3"), ("BENCH_REFRESH_RUN", "a b"),
                          ("BENCH_REFRESH_RUN", "../x"), ("BENCH_P2K_RUN_UNIT", "u;x"), ("BENCH_P2K_FOLLOW_UNIT", "$(x)")):
            with refresh_env(**{name: bad}), patch.object(T, "run_remote", side_effect=AssertionError("must not run")):
                with self.assertRaises(SystemExit):
                    R.main()


class RefreshTransport(unittest.TestCase):
    """The refresh honours the wrapper's exit status and needs the end marker."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.t = Path(self.tmp.name)
        self.overlay = self.t / "overlay.json"
        self.overlay.write_text(json.dumps({"models": {"example": {"prime2k": {"status": "queued"}}}}))
        self.before = self.overlay.read_text()
        p = refresh_env(); p.start(); self.addCleanup(p.stop)
        p = patch.object(R, "OVERLAY", self.overlay); p.start(); self.addCleanup(p.stop)
        p = patch.object(R.sys, "argv", ["refresh", "--no-deploy"]); p.start(); self.addCleanup(p.stop)

    def wrap(self, body):
        os.environ["BENCH_REMOTE_CMD"] = script(self.t / "remote.sh", "cat >/dev/null\n" + body)

    def refresh(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            R.main()
        return buf.getvalue()

    def test_partial_output_with_a_nonzero_exit_changes_nothing(self):
        self.wrap('echo "RUN active"; echo "FOLLOW inactive"; echo "tools ok=5 err=0"; echo "STATUS-END 0"; exit 3\n')
        with self.assertRaises(SystemExit):
            self.refresh()
        self.assertEqual(self.overlay.read_text(), self.before)

    def test_output_without_the_end_marker_changes_nothing(self):
        self.wrap('echo "RUN active"; echo "FOLLOW inactive"; echo "tools ok=5 err=0"\n')
        with self.assertRaises(SystemExit):
            self.refresh()
        self.assertEqual(self.overlay.read_text(), self.before)

    def test_a_complete_answer_updates_the_overlay_only(self):
        self.wrap('echo "RUN active"; echo "FOLLOW inactive"; echo "tools ok=5 err=0"; echo "STATUS-END 0"\n')
        out = self.refresh()
        self.assertIn("overlay 5 of 100", out)
        self.assertEqual(json.loads(self.overlay.read_text())["models"]["example"]["prime2k"]["progress"], {"done": 5, "total": 100})


    def test_the_fixture_transport_in_the_repo_gives_the_documented_answer(self):
        os.environ["BENCH_REMOTE_CMD"] = str(Path(__file__).parent / "fixtures" / "refresh" / "fake-bench-host.sh")
        out = self.refresh()
        self.assertIn("overlay 40 of 100", out)
        self.assertEqual(json.loads(self.overlay.read_text())["models"]["example"]["prime2k"],
                         {"status": "running", "progress": {"done": 40, "total": 100}})


if __name__ == "__main__":
    unittest.main()
