"""One lock for every Bench backend run, and the bench export step (fix round 1, review).

C6: a scheduled run takes RUN_LOCK (state/benchtab-run.lock) before it reads or writes anything (fetches, state, export, deploy) and holds it
to the end, so two runs never overlap. The standalone entry points that write state or deploy (choice1k.py --fetch, bench_export.py,
prime2k_gate.py mark-done) take the same lock. A child process a holder starts gets the held lock's file descriptor
(BENCHTAB_RUN_LOCK_FD + pass_fds): flock on the same open file description succeeds, so the child runs under its parent's lock instead
of refusing; a descriptor that is not RUN_LOCK is ignored and the lock is taken normally.

C5: the bench step is isolated: a timeout, a missing tool, a nonzero exit or any exception is logged and returned as an exit code, never raised.

Site-specific deploy steps that used to live here are not part of this repo. The lock path is BENCHTAB_RUN_LOCK (default: state/benchtab-run.lock)."""
from __future__ import annotations

import fcntl
import os
import subprocess
import sys
from pathlib import Path

import bench_paths

RUN_LOCK = bench_paths.env_path("BENCHTAB_RUN_LOCK", bench_paths.state("benchtab-run.lock"))
FD_ENV = "BENCHTAB_RUN_LOCK_FD"
HERE = Path(__file__).resolve().parent


class Busy(Exception):
    pass


def acquire(path=None):
    """The held lock (an open file; keep a reference for as long as the run lasts). Raises Busy if another run holds it."""
    path = Path(path or RUN_LOCK)
    fd = os.environ.get(FD_ENV)
    if fd and fd.isdigit():
        try:
            a, b = os.fstat(int(fd)), os.stat(path)
            if (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino):
                f = os.fdopen(int(fd), "a", closefd=False)
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)  # the same open file description as the parent's: succeeds
                return f
        except (OSError, BlockingIOError):
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        raise Busy(f"another benchtab run holds {path}")
    return f


def child(lockf):
    """kwargs for subprocess.run so a child runs under this held lock."""
    return {"env": dict(os.environ, **{FD_ENV: str(lockf.fileno())}), "pass_fds": (lockf.fileno(),)}


def bench(deploy_too, log=print, export=None):
    """The bench feed under this run's lock (the caller holds it): local export every hour, deploy with --deploy. Never raises."""
    try:
        if export is None:
            import bench_export
            export = bench_export.run
        rc = export(deploy_too=deploy_too, log=log)
        if rc: log(f"BENCH EXPORT FAILED (deploy exit {rc}); the last good release stays live")
        return rc
    except Exception as e:
        log(f"BENCH EXPORT FAILED {type(e).__name__}: {e} (the last good release stays live)"); return 3
