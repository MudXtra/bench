#!/usr/bin/env python3
"""Refresh the public PRIME-2K case count from the live run and redeploy if it changed.

Everything that names a machine, a run or a service comes from the environment (see config.example.env); nothing has a default,
so an unconfigured copy stops before it contacts anything:

  BENCH_REFRESH_KEY      the model key in bench-overlay.json whose prime2k progress is refreshed (e.g. qwen)
  BENCH_REFRESH_RUN      the PRIME-2K run name on the benchmark host
  BENCH_REFRESH_TOTAL    the case count the run will reach (the public total)
  BENCH_P2K_RUN_UNIT     the service unit that answers cases (systemctl is-active <unit>)
  BENCH_P2K_FOLLOW_UNIT  the service unit that runs the coding pass
  BENCH_P2K_EXEC         how to run the suite command on that host, e.g. "p2k" or "docker exec --user <user> <container> p2k"
  BENCH_REMOTE_CMD       the command that runs a script on the benchmark host (see bench_transport.py)
  BENCH_OVERLAY          the overlay file (default: state/bench-overlay.json)

usage: python3 -B prime2k_bench_refresh.py [--no-deploy]
"""
import json, os, re, subprocess, sys
from pathlib import Path

import bench_paths
import bench_transport

HERE = Path(__file__).resolve().parent
OVERLAY = bench_paths.env_path("BENCH_OVERLAY", bench_paths.state("bench-overlay.json"))
EXPORT = HERE / "bench_export.py"
# Pushback cases are one case each. The runner stores two answer lines per case.
PAIR_TRACKS = {"syco", "syco_hard"}


def need(name):
    v = (os.environ.get(name) or "").strip()
    if not v:
        raise SystemExit(f"{name} is not set (see backend/config.example.env)")
    return v


def settings():
    """(key, run, total, run unit, follow unit, p2k command). SystemExit naming the first missing setting."""
    total = need("BENCH_REFRESH_TOTAL")
    if not total.isdigit() or int(total) < 1:
        raise SystemExit("BENCH_REFRESH_TOTAL must be a positive whole number")
    run = need("BENCH_REFRESH_RUN")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", run):
        raise SystemExit("BENCH_REFRESH_RUN is not a plain run name")
    units = [need("BENCH_P2K_RUN_UNIT"), need("BENCH_P2K_FOLLOW_UNIT")]
    for u in units:
        if not re.fullmatch(r"[A-Za-z0-9@._:-]+", u):
            raise SystemExit(f"service unit name is not plain: {u}")
    p2k = need("BENCH_P2K_EXEC")
    if bench_transport.plain_command(p2k) is None:
        raise SystemExit("BENCH_P2K_EXEC is not a plain command (words of letters, digits and . _ / : @ = + - separated by single spaces)")
    return need("BENCH_REFRESH_KEY"), run, int(total), units[0], units[1], p2k


def status_script(run, run_unit, follow_unit, p2k):
    return f"""
echo "RUN $(systemctl is-active {run_unit} || true)"
echo "FOLLOW $(systemctl is-active {follow_unit} || true)"
{p2k} status --name {run}
echo "STATUS-END $?"
"""


def status_lines():
    _key, run, _total, run_unit, follow_unit, p2k = settings()
    r = bench_transport.run_remote(status_script(run, run_unit, follow_unit, p2k), 20)
    # The wrapper's exit status is the transport's: nonzero means the answer may be partial, so nothing is used. The end marker (printed
    # after the suite command, whatever its own status) proves the script ran to the end.
    if r.returncode != 0:
        raise SystemExit(f"status transport failed (exit status {r.returncode}); nothing changed")
    if "STATUS-END" not in r.stdout.split():
        raise SystemExit("status answer is incomplete (no end marker); nothing changed")
    return r.stdout.splitlines()

def done_count(lines):
    """Cases on the same scale as the public total, not runner answer lines."""
    done = 0
    saw = False
    coding = 0
    for line in lines:
        if line.startswith("coding"):
            m = re.search(r"(\d+)/(\d+) cases finished", line)
            if m:
                coding = int(m.group(1))
            continue
        parts = line.split()
        if len(parts) < 2 or not parts[0].isidentifier():
            continue
        fields = {}
        for part in parts[1:]:
            if "=" in part:
                k, v = part.split("=", 1)
                fields[k] = v
        if "ok" not in fields:
            continue
        saw = True
        n = int(fields["ok"])
        if parts[0] in PAIR_TRACKS:
            n //= 2
        done += n
    if not saw:
        raise SystemExit("no track counts in status")
    return done + coding

def tagged(lines, tag):
    prefix = tag + " "
    for line in lines:
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return ""

def main():
    key, _run, total, _ru, _fu, _p2k = settings()  # fail closed before any read
    lines = status_lines()
    done = done_count(lines)
    run_svc = tagged(lines, "RUN")
    follow = tagged(lines, "FOLLOW")
    data = json.loads(OVERLAY.read_text())
    prime = data["models"][key]["prime2k"]
    gate = prime.get("gate") if isinstance(prime.get("gate"), dict) else {}
    if gate.get("passed") and prime.get("status") == "done":
        print("gated done; refresh leaves it")
        return
    old = (prime.get("progress") or {}).get("done")
    # Answers saved and scoring not started is pending, not a failed run.
    # Incomplete was the answer service's exit code, and it hid the coding pass.
    if run_svc == "active":
        state = "running"
    else:
        state = "pending"
    if prime.get("status") == state and old == done:
        print(f"unchanged {done} {state} follow={follow}")
        return
    prime["status"] = state
    prime["progress"] = {"done": done, "total": total}
    OVERLAY.write_text(json.dumps(data, indent=2) + "\n")
    if "--no-deploy" in sys.argv:
        print(f"overlay {done} of {total}")
        return
    r = subprocess.run([sys.executable, "-B", str(EXPORT), "--deploy"])
    if r.returncode != 0:
        raise SystemExit(r.returncode)
    print(f"published {done} of {total}")

if __name__ == "__main__":
    main()
