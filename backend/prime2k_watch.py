#!/usr/bin/env python3
"""Notify-only watcher for a PRIME-2K answer run (the design notes are not part of this repo).

Polls read-only status. On a partial stop, a stall, or a host it cannot reach, it appends one
JSON line to state/prime2k-alerts.jsonl, prints one PRIME2K ALERT line, and exits 10. It never
starts, resumes, or stops a run.
A coding subset declared in state/prime2k-planned.json counts as complete when those cases are finished; an undeclared run still uses the full status total.

  python3 -B prime2k_watch.py --run RUN [--interval 300] [--stall 1800]
  python3 -B prime2k_watch.py --follow [--interval 300] [--stall 1800]   # r2: standing; watches every run it finds
  python3 -B prime2k_watch.py --test-alert                             # r2: labeled TEST alert for the delivery drill

--follow never needs a per-run start: each poll lists the runs that have a live process on the benchmark host (p2k run|coding --name X,
and, when BENCH_P2K_FOLLOW_SCRIPT / BENCH_P2K_RUN_DIR_PREFIX are set, that helper script or per-run folder; names ending -smoke are skipped) and watches each with the same rules.
It exits only to alert (10), on a crash (11), or for a TEST (10). A no-progress alert already in the ledger for the same
run and progress is not repeated after a relaunch; an unreachable alert is not repeated within 6 hours.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import time
from pathlib import Path

import bench_paths
import bench_transport
import prime2k_gate as G

ALERTS = bench_paths.state("prime2k-alerts.jsonl")
PLANNED = bench_paths.state("prime2k-planned.json")


def load_planned(run, path=None):
    """Case ids declared for this run, or None. Never raises. Keys starting with '_' are ignored."""
    path = PLANNED if path is None else path
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(run, str) or run.startswith("_"):
        return None
    entry = data.get(run)
    if run not in data or not isinstance(entry, dict):
        return None
    cases = entry.get("cases")
    if (not isinstance(cases, list) or not cases or not all(isinstance(c, str) and c for c in cases)
            or len(set(cases)) != len(cases)):
        return None
    return list(cases)


def gaps(status, cases):
    """answer_gaps, using a declared subset as the coding total. Does not mutate status.

    A finished count above the subset size still differs from that total, so the check fails closed.
    """
    if cases is None or status["coding"] is None:
        return G.answer_gaps(status)
    view = dict(status)
    view["coding"] = dict(status["coding"], total=len(cases))
    return G.answer_gaps(view)


def _stamp():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def signature(status):
    """ok+errors of every track, in status order, plus coding cases finished."""
    tracks = tuple(t["ok"] + t["errors"] for t in status["tracks"].values())
    coding = None if status["coding"] is None else status["coding"]["finished"]
    return tracks + (coding,)


def incomplete_detail(status, cases=None):
    parts = [f"{name} missing={t['missing']} errors={t['errors']}" for name, t in status["tracks"].items()]
    coding = status["coding"]
    if coding is None:
        parts.append("coding absent")
    elif cases is not None:
        parts.append(f"coding {coding['finished']}/{len(cases)} planned (status total {coding['total']})")
    else:
        parts.append(f"coding {coding['finished']}/{coding['total']}")
    return "; ".join(parts)


def _stopped(state):
    # `failed` is a stop too (a crashed unit is not `inactive`, and it still has to be heard).
    return state in ("inactive", "failed")


def _alert(run, kind, detail, alerts, stamp, log, sig=None, test=False):
    row = {"t": stamp(), "run": run, "kind": kind, "detail": detail}
    if sig is not None:
        row["sig"] = list(sig)
    if test:
        row["test"] = True
    line = json.dumps(row, ensure_ascii=False)
    try:  # B2: an unwritable alert file must not turn the alert into a silent traceback
        path = Path(alerts)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError as e:
        detail = f"{detail} (alert file not written: {e})"
    if test:
        log(f"PRIME2K ALERT TEST {run}: {detail} -- TEST ONLY: marked TEST; nothing is wrong; no action needed")
    else:
        log(f"PRIME2K ALERT {kind} {run}: {detail} -- notify the operator; do not rerun")
    return 10


def watch(run, reader, interval=300, stall=1800, sleep=None, now=None, alerts=None, stamp=None, log=None,
          planned=None):
    """Loop until the answers are complete or an alert fires. `reader` is the only I/O besides the alert file."""
    sleep = sleep or time.sleep
    now = now or time.monotonic
    alerts = ALERTS if alerts is None else alerts
    stamp = stamp or _stamp
    log = log or print
    planned = load_planned if planned is None else planned
    fail_since = None
    last_sig = None
    last_change = None
    inactive_streak = 0
    while True:
        try:
            lines = reader()
            status = G.parse_status(lines)
            if not status["tracks"]:
                raise RuntimeError("no track counts in status")
        except Exception:  # integration: any read/parse failure counts toward `unreachable`, never a silent crash
            if fail_since is None:
                fail_since = now()
            elapsed = now() - fail_since
            if elapsed >= stall:
                return _alert(run, "unreachable", f"status unreadable for {int(elapsed // 60)} min", alerts, stamp, log)
            inactive_streak = 0
            sleep(interval)
            continue
        fail_since = None
        sig = signature(status)
        if last_sig is None or sig != last_sig:
            last_sig = sig
            last_change = now()
        if _stopped(status["run"]) and _stopped(status["follow"]):
            inactive_streak += 1
            if inactive_streak >= 2:
                cases = planned(run)  # only at the stop decision, so a declaration written after launch counts
                if not gaps(status, cases):
                    extra = f" (planned subset {len(cases)})" if cases else ""
                    log(f"PRIME2K WATCH DONE {run} answers complete; grading next{extra}")
                    return 0
                return _alert(run, "incomplete-exit", incomplete_detail(status, cases), alerts, stamp, log)
        else:
            inactive_streak = 0
            # integration: any state other than both stopped (active, activating, deactivating, unknown) is held to the stall rule
            elapsed = now() - last_change
            if elapsed >= stall:
                return _alert(run, "no-progress", f"{int(elapsed // 60)} min since last change", alerts, stamp, log)
        sleep(interval)


_AWK_ACTIVE = r'''
function ends(s, t) { return length(s) >= length(t) && substr(s, length(s) - length(t) + 1) == t }
{
  for (i = 1; i < NF; i++) {
    if ($i == "p2k" && ($(i + 1) == "run" || $(i + 1) == "coding")) {
      for (j = i + 2; j <= NF; j++) {
        if ($j == "--name" && j < NF) seen[$(j + 1)] = 1
        else if (index($j, "--name=") == 1) seen[substr($j, 8)] = 1
      }
    }
    if (fs != "" && ($i == fs || ends($i, "/" fs))) seen[$(i + 1)] = 1
  }
  if (rd != "" && (p = index($0, rd)) > 0) {
    rest = substr($0, p + length(rd))
    if (match(rest, /^[A-Za-z0-9._-]+\//)) seen[substr(rest, 1, RLENGTH - 1)] = 1
  }
}
END { for (k in seen) print "ACTIVE " k }
'''


def parse_active(lines):
    """Run names with a live process, minus smoke runs and anything that is not a valid run name."""
    out = set()
    for line in lines:
        if line.startswith("ACTIVE "):
            name = line[7:].strip()
            if G.NAME_RE.fullmatch(name) and not name.endswith("-smoke"):
                out.add(name)
    return out


def read_active(timeout=G.BOS_TIMEOUT):
    script = "set +e\necho P2K-ACTIVE-BEGIN\nps -eo args= | awk " + " ".join(G.shlex.quote(x) for x in G.awk_vars()) + " " + G.shlex.quote(_AWK_ACTIVE) + "\necho P2K-ACTIVE-END\n"
    r = bench_transport.run_remote(script, timeout)  # BENCH_REMOTE_CMD; unset = NotConfigured (a RuntimeError)
    if "P2K-ACTIVE-END" not in (r.stdout or ""):
        raise RuntimeError((r.stderr or "").strip()[-400:] or f"process list failed {r.returncode}")
    return r.stdout.splitlines()


def _ledger(alerts):
    rows = []
    try:
        with Path(alerts).open(encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return rows


def _parse_t(s):
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def already_alerted(alerts, run, kind, sig, wall=None, window_h=6):
    """no-progress: same run + same progress already alerted. unreachable: one within window_h hours."""
    wall = wall or dt.datetime.now(dt.timezone.utc)
    for row in _ledger(alerts):
        if row.get("test") or row.get("kind") != kind or row.get("run") != run:
            continue
        if kind == "no-progress" and sig is not None and row.get("sig") == list(sig):
            return True
        if kind == "unreachable":
            t = _parse_t(row.get("t"))
            if t is not None and (wall - t).total_seconds() < window_h * 3600:
                return True
    return False


class RunState:
    """Per-run rules of watch(), one poll at a time: None, ("done", line) or ("alert", kind, detail, sig)."""

    def __init__(self, run, stall, now, planned=None):
        self.run, self.stall, self.now = run, stall, now
        self.fail_since = self.last_sig = self.last_change = None
        self.inactive_streak = 0
        self.planned = load_planned if planned is None else planned

    def step(self, lines):
        try:
            status = G.parse_status(lines)
            if not status["tracks"]:
                raise RuntimeError("no track counts in status")
        except Exception:
            if self.fail_since is None:
                self.fail_since = self.now()
            elapsed = self.now() - self.fail_since
            self.inactive_streak = 0
            if elapsed >= self.stall:
                return ("alert", "unreachable", f"status unreadable for {int(elapsed // 60)} min", None)
            return None
        self.fail_since = None
        sig = signature(status)
        if self.last_sig is None or sig != self.last_sig:
            self.last_sig, self.last_change = sig, self.now()
        if _stopped(status["run"]) and _stopped(status["follow"]):
            self.inactive_streak += 1
            if self.inactive_streak >= 2:
                cases = self.planned(self.run)
                if not gaps(status, cases):
                    extra = f" (planned subset {len(cases)})" if cases else ""
                    return ("done", f"PRIME2K WATCH DONE {self.run} answers complete; grading next{extra}")
                return ("alert", "incomplete-exit", incomplete_detail(status, cases), sig)
            return None
        self.inactive_streak = 0
        elapsed = self.now() - self.last_change
        if elapsed >= self.stall:
            return ("alert", "no-progress", f"{int(elapsed // 60)} min since last change", sig)
        return None


def follow(active_reader, status_reader, interval=300, stall=1800, sleep=None, now=None, alerts=None, stamp=None, log=None,
           wall=None, max_polls=None, planned=None):
    """Standing watch. Exits only with an alert (10). `max_polls` is for tests (returns 0 when reached)."""
    sleep = sleep or time.sleep
    now = now or time.monotonic
    alerts = ALERTS if alerts is None else alerts
    stamp = stamp or _stamp
    log = log or print
    runs, list_fail_since, polls = {}, None, 0
    log("PRIME2K FOLLOW started; watching every live PRIME-2K run")
    while max_polls is None or polls < max_polls:
        polls += 1
        try:
            found = parse_active(active_reader())
            list_fail_since = None
        except Exception:
            found = set()
            if list_fail_since is None:
                list_fail_since = now()
            elapsed = now() - list_fail_since
            if elapsed >= stall and not already_alerted(alerts, "*", "unreachable", None, wall=wall and wall()):
                return _alert("*", "unreachable", f"process list unreadable for {int(elapsed // 60)} min", alerts, stamp, log)
        for name in sorted(found - set(runs)):
            runs[name] = RunState(name, stall, now, planned=planned)
            log(f"PRIME2K FOLLOW watching {name}")
        for name in sorted(runs):
            try:
                lines = status_reader(name)
            except Exception:
                lines = []
            got = runs[name].step(lines)
            if got is None:
                continue
            if got[0] == "done":
                log(got[1])
                del runs[name]
                continue
            _, kind, detail, sig = got
            if already_alerted(alerts, name, kind, sig, wall=wall and wall()):
                if kind == "no-progress":
                    runs[name].last_change = now()  # already reported; check again after another stall
                else:
                    runs[name].fail_since = now()
                continue
            return _alert(name, kind, detail, alerts, stamp, log, sig=sig)
        sleep(interval)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Notify-only PRIME-2K partial-run watcher")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run")
    mode.add_argument("--follow", action="store_true")
    mode.add_argument("--test-alert", action="store_true")
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--stall", type=int, default=1800)
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else 2
    if args.interval < 1 or args.stall < 1:
        print("interval and stall must be >= 1")
        return 2
    if args.test_alert:
        return _alert("drill", "TEST", "delivery drill: watcher exit -> owner wake -> route to main", ALERTS, _stamp, print,
                      test=True)
    label = "follow" if args.follow else args.run
    if args.run is not None and not G.NAME_RE.fullmatch(args.run):
        print("bad run name")
        return 2
    try:
        if args.follow:
            return follow(read_active, lambda name: G.read_status_lines(name), interval=args.interval, stall=args.stall)
        return watch(args.run, reader=lambda: G.read_status_lines(args.run), interval=args.interval, stall=args.stall)
    except Exception as e:  # B2: the watcher itself dying is an alert too
        print(f"PRIME2K ALERT watcher-died {label}: {type(e).__name__}: {e} -- notify the operator; do not rerun")
        return 11


if __name__ == "__main__":
    sys.exit(main())
