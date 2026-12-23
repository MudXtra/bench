"""How the backend talks to the two machines it never runs on. Both are configured commands; nothing is implicit.

  BENCH_REMOTE_CMD   the benchmark host (where the PRIME-2K / Choice 1K runs and their reports live). Read only.
                     Called as   <argv...> <timeout-seconds>   with a shell script on standard input; the script's
                     standard output comes back. The command is split into an argument list with shlex and started
                     without a shell, so nothing in it is evaluated locally.
  BENCH_DEPLOY_CMD   the deploy host (where the nginx container for the Bench site lives). Called as   <argv...>   with a
                     shell script on standard input; returns (stdout, stderr). Same rules: no local shell.

If the variable is unset or empty the call fails with NotConfigured. There is no default command: a missing setting can never
reach out to a machine by accident. Tests pass their own runner function instead of using these.

The default deploy runner (run_deploy) also needs the private scrub patterns (BENCH_SCRUB_PATTERNS): a library caller cannot reach the
deploy host with it unless that is configured. It talks to the deploy host even for a dry run (the listing), so the rule is the same.
A nonzero exit status from the wrapper raises TransportFailed (with what was printed) instead of returning partial output.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess

import bench_scrub

REMOTE_ENV = "BENCH_REMOTE_CMD"
DEPLOY_ENV = "BENCH_DEPLOY_CMD"


class NotConfigured(RuntimeError):
    """A needed BENCH_* setting is missing or empty."""


class TransportFailed(RuntimeError):
    """The wrapper exited with a nonzero status. `status`, `stdout` and `stderr` hold what it returned; the message has none of it."""

    def __init__(self, status, stdout="", stderr=""):
        super().__init__(f"the deploy transport exited with status {status}")
        self.status, self.stdout, self.stderr = status, stdout or "", stderr or ""


# A command that is spliced into a script as text (BENCH_P2K_EXEC): words of plain characters separated by single spaces.
# No quotes, no escapes, no $ ` ; & | < > ( ) # * ? ~ or newline, and the first word is not an option.
_PLAIN_COMMAND = re.compile(r"[A-Za-z0-9_./:@=+][A-Za-z0-9_./:@=+-]*(?: [A-Za-z0-9_./:@=+-]+)*")


def plain_command(text):
    """`text` when it is a plain command line (see _PLAIN_COMMAND), else None."""
    return text if isinstance(text, str) and len(text) <= 300 and _PLAIN_COMMAND.fullmatch(text) else None


def argv(env_name: str) -> list[str]:
    """The configured command as an argument list. Raises NotConfigured when it is unset, empty or not splittable."""
    raw = (os.environ.get(env_name) or "").strip()
    if not raw:
        raise NotConfigured(f"{env_name} is not set (see backend/config.example.env)")
    try:
        parts = shlex.split(raw)
    except ValueError as e:
        raise NotConfigured(f"{env_name} cannot be split into a command: {e}")
    if not parts:
        raise NotConfigured(f"{env_name} is empty")
    return parts


def check_command(env_name: str) -> list[str]:
    """argv(env_name), and the program must be runnable (a file with the execute bit, or a name found on PATH). Messages name only the
    setting, never the command or its path."""
    parts = argv(env_name)
    prog = parts[0]
    ok = (os.path.isfile(prog) and os.access(prog, os.X_OK)) if "/" in prog else bool(shutil.which(prog))
    if not ok:
        raise NotConfigured(f"{env_name} does not name a program that can be run")
    return parts


def run_remote(script: str, timeout: int = 60, extra_timeout: int = 30) -> subprocess.CompletedProcess:
    """Run `script` on the benchmark host: <BENCH_REMOTE_CMD> <timeout> with the script on stdin. Read-only use only."""
    cmd = argv(REMOTE_ENV) + [str(timeout)]
    return subprocess.run(cmd, input=script, capture_output=True, text=True, timeout=timeout + extra_timeout)


def run_deploy(script: str, timeout: int = 170) -> tuple[str, str]:
    """Run `script` on the deploy host: <BENCH_DEPLOY_CMD> with the script on stdin. Returns (stdout, stderr).
    Needs BENCH_DEPLOY_CMD (NotConfigured) and the private scrub patterns (bench_scrub.ScrubConfigError) before it starts anything.
    A nonzero exit status raises TransportFailed."""
    cmd = check_command(DEPLOY_ENV)
    bench_scrub.require_config()
    r = subprocess.run(cmd, input=script, capture_output=True, text=True, timeout=timeout + 30)
    if r.returncode != 0:
        raise TransportFailed(r.returncode, r.stdout, r.stderr)
    return r.stdout, r.stderr


def batches(items, limit: int = 6_000_000):
    """Group [(name, bytes)] into lists whose raw bytes stay at or under `limit` (a single larger item gets its own list)."""
    cur, size = [], 0
    for name, data in items:
        if cur and size + len(data) > limit:
            yield cur
            cur, size = [], 0
        cur.append((name, data))
        size += len(data)
    if cur:
        yield cur
