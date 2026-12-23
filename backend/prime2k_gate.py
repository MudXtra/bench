#!/usr/bin/env python3
"""PRIME-2K complete-before-publish gate (the design notes are not part of this repo).

A run is publishable only when every scored case is answered or has a written exclusion, grading
(including the judge pass) is finished, and the review queue is empty. Read-only against the benchmark host.

  python3 -B prime2k_gate.py check --run RUN [--graded GRADED]
  python3 -B prime2k_gate.py mark-done --key KEY --run RUN [--graded GRADED]
  python3 -B prime2k_gate.py selftest

Exit: 0 pass | 1 gate failed | 2 usage | 3 could not read live state | 6 lock busy (mark-done).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import bench_paths
import bench_transport
import prime2k_verdict as V

EXCLUSIONS = bench_paths.state("prime2k-exclusions.json")
RUNS = bench_paths.state("prime2k-runs.json")  # r2 item 4: overlay key -> the one run (and graded names) it may be gated with
OVERLAY = bench_paths.env_path("BENCH_OVERLAY", bench_paths.state("bench-overlay.json"))
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "gate"  # synthetic captures for `selftest` and the tests
# The command that runs a PRIME-2K suite command on the benchmark host (written into the remote script). Set it to e.g.
# "docker exec --user <user> <container> p2k" when the suite runs in a container; the default is a plain `p2k` on the remote PATH.
P2K = os.environ.get("BENCH_P2K_EXEC", "p2k")
BOS_TIMEOUT = 20


def p2k_cmd():
    """The suite command, checked as a plain command line (it is spliced into the remote script as text; see bench_transport.plain_command).
    Raises ValueError without repeating the value."""
    cmd = bench_transport.plain_command(P2K)
    if cmd is None:
        raise ValueError("BENCH_P2K_EXEC is not a plain command (words of letters, digits and . _ / : @ = + - separated by single spaces)")
    return cmd
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
CODING_RE = re.compile(r"(\d+)/(\d+) cases finished")


def now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _num(v):
    if v is None or v == "None":
        return None
    return int(v)


def parse_status(lines):
    """tracks, coding {finished, total}|None, and RUN/FOLLOW service states. Pair tracks stay raw lines."""
    tracks, coding, run, follow = {}, None, "", ""
    for line in lines:
        if line.startswith("RUN "):
            run = line[4:].strip()
            continue
        if line.startswith("FOLLOW "):
            follow = line[7:].strip()
            continue
        if line.startswith("coding") and CODING_RE.search(line):
            finished, total = CODING_RE.search(line).groups()
            coding = {"finished": int(finished), "total": int(total)}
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
        tracks[parts[0]] = {"ok": int(fields["ok"]), "errors": int(fields.get("errors", "0")),
                            "expected": _num(fields.get("expected")), "missing": _num(fields.get("missing"))}
    return {"tracks": tracks, "coding": coding, "run": run, "follow": follow}


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _count(cell):
    m = re.fullmatch(r"(-?\d+)(?:\s*\((.*)\))?", cell.strip())
    if not m:
        return None, ""
    return int(m.group(1)), (m.group(2) or "").strip()


def _col(header, cells, name):
    for i, h in enumerate(header):
        if h == name:
            return cells[i] if i < len(cells) else ""
    return ""


def parse_report(text):
    """None when the run has no report yet. Otherwise the ## Classes rows (no ↳ sub-rows) and judge_run."""
    if text is None or ("no report yet" in text and "## Classes" not in text):
        return None
    lines = text.splitlines()
    classes, header, in_table = [], None, False
    for line in lines:
        if line.strip() == "## Classes":
            in_table = True
            continue
        if in_table and line.startswith("## "):
            break
        if not in_table or not line.startswith("|"):
            continue
        cells = _cells(line)
        if not cells:
            continue
        if header is None:
            if cells[0] == "Class":
                header = cells
            continue
        if set(cells[0]) <= set("-:"):
            continue
        if cells[0].startswith("↳"):
            continue
        items, _ = _count(_col(header, cells, "Items"))
        graded, _ = _count(_col(header, cells, "Graded"))
        ungraded, ungraded_note = _count(_col(header, cells, "Ungraded"))
        errors, errors_note = _count(_col(header, cells, "Errors"))
        classes.append({"class": cells[0], "items": items, "graded": graded, "ungraded": ungraded,
                        "ungraded_note": ungraded_note, "errors": errors, "errors_note": errors_note})
    judge_run = False  # integration: fail closed; a report with no Judges section is not a finished judge pass
    in_judges = False
    blob = []
    for line in lines:
        if line.startswith("## Judges"):
            in_judges = judge_run = True
            continue
        if in_judges and line.startswith("## "):
            break
        if in_judges:
            blob.append(line)
    if "No judge run" in "\n".join(blob):
        judge_run = False
    return {"classes": classes, "judge_run": judge_run}


def review_done(text):
    text = text or ""
    return "no audit item needs a person" in text and "review queue is empty" in text


def load_exclusions(path, graded):
    """[] when the file or the graded-run name is missing. Raises on a malformed file."""
    path = Path(path)
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not an object")
    rows = data.get(graded, [])
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ValueError(f"exclusions for {graded} are not a list")
    return rows


# r2: the run's services are found by process, not by fixed unit names. A run is the suite command (`p2k run|coding --name <run>`: that
# is the suite's own command line, an input protocol). Two more signs of a running coding pass depend on how one host is laid out and
# are therefore settings, both optional and unset by default (then only the suite command counts):
#   BENCH_P2K_FOLLOW_SCRIPT     the file name of a helper script that is started as `<script> <run> ...`
#   BENCH_P2K_RUN_DIR_PREFIX    the start of a per-run folder, `<prefix><run>/`, that a running pass keeps scripts in
# Exact token match on --name, so <run>-smoke never counts as <run>.
FOLLOW_SCRIPT_ENV, RUN_DIR_PREFIX_ENV = "BENCH_P2K_FOLLOW_SCRIPT", "BENCH_P2K_RUN_DIR_PREFIX"
_FOLLOW_SCRIPT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_RUN_DIR_PREFIX_RE = re.compile(r"/[A-Za-z0-9._/-]{0,199}")


def awk_vars():
    """awk -v arguments for the two optional host-layout settings. Raises ValueError (naming the setting only) when one is not plain."""
    fs = os.environ.get(FOLLOW_SCRIPT_ENV, "").strip()
    rd = os.environ.get(RUN_DIR_PREFIX_ENV, "").strip()
    if fs and not _FOLLOW_SCRIPT_RE.fullmatch(fs):
        raise ValueError(f"{FOLLOW_SCRIPT_ENV} is not a plain file name")
    if rd and (not _RUN_DIR_PREFIX_RE.fullmatch(rd) or ".." in rd.split("/") or "//" in rd):
        raise ValueError(f"{RUN_DIR_PREFIX_ENV} is not a plain absolute path prefix")
    return ["-v", f"fs={fs}", "-v", f"rd={rd}"]


_AWK_STATE = r'''
function named(i,   j) {
  for (j = i + 2; j <= NF; j++) {
    if ($j == "--name" && $(j + 1) == n) return 1
    if ($j == "--name=" n) return 1
  }
  return 0
}
function ends(s, t) { return length(s) >= length(t) && substr(s, length(s) - length(t) + 1) == t }
{
  for (i = 1; i < NF; i++) {
    if ($i == "p2k" && $(i + 1) == "run" && named(i)) r = 1
    if ($i == "p2k" && $(i + 1) == "coding" && named(i)) f = 1
    if (fs != "" && ($i == fs || ends($i, "/" fs)) && $(i + 1) == n) f = 1
  }
  if (rd != "" && index($0, rd n "/")) f = 1
}
END { print "RUN " (r ? "active" : "inactive"); print "FOLLOW " (f ? "active" : "inactive") }
'''


def state_script(run):
    """Shell lines that print `RUN active|inactive` and `FOLLOW active|inactive` for this run from the process table."""
    if not NAME_RE.fullmatch(run or ""):
        raise ValueError("bad run name")
    extra = " ".join(shlex.quote(x) for x in awk_vars())
    return f"ps -eo args= | awk -v n={shlex.quote(run)} {extra} {shlex.quote(_AWK_STATE)}\n"


def load_runs(path=None):
    """{key: {"run": str, "graded": [str]}}; graded defaults to [run, run + "-judged"]. Raises on a malformed file."""
    path = Path(path or RUNS)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not an object")
    out = {}
    for key, b in data.items():
        if key.startswith("_"):
            continue
        if not isinstance(b, dict) or not isinstance(b.get("run"), str) or not NAME_RE.fullmatch(b["run"]):
            raise ValueError(f"binding for {key} needs a valid run")
        graded = b.get("graded", [b["run"], b["run"] + "-judged"])
        if not isinstance(graded, list) or not all(isinstance(g, str) and NAME_RE.fullmatch(g) for g in graded):
            raise ValueError(f"binding for {key}: graded must be a list of run names")
        out[key] = {"run": b["run"], "graded": list(graded)}
    return out


def binding_problems(key, run, graded, path=None):
    """r2 item 4: [] only when KEY is bound to exactly RUN and GRADED is one of its graded names. Fails closed."""
    try:
        runs = load_runs(path)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        return [f"run binding unreadable: {e}"]
    b = runs.get(key)
    if b is None:
        return [f"no run binding for key {key} in {Path(path or RUNS).name}"]
    out = []
    if run != b["run"]:
        out.append(f"key {key} is bound to run {b['run']}, not {run}")
    if graded not in b["graded"]:
        out.append(f"key {key}: graded {graded} is not one of {', '.join(b['graded'])}")
    return out


GRADES_FROM_RE = re.compile(r"from `/data/grades/([^/`]+)/grades`")


def report_run(text):
    """The graded-run name the report says it was built from, or None."""
    m = GRADES_FROM_RE.search(text or "")
    return m.group(1) if m else None


def track_problems(status):
    """r2 item 3: what is wrong with the track counts themselves. Unanswered cases are NOT a failure here; they show as
    class shortfall in the report and must be answered or excluded there."""
    reasons = []
    for name, t in status["tracks"].items():
        if t["expected"] is None:
            continue
        if t["missing"] is None or t["missing"] < 0 or t["ok"] + t["errors"] + t["missing"] != t["expected"]:
            reasons.append(f"track {name}: counts inconsistent (ok {t['ok']} + errors {t['errors']} + missing {t['missing']} "
                           f"!= expected {t['expected']})")
    coding = status["coding"]
    if coding is None:
        reasons.append("coding absent")
    elif coding["finished"] > coding["total"]:
        reasons.append(f"coding {coding['finished']}/{coding['total']} cases finished is impossible")
    return reasons


def answer_gaps(status):
    """Rule 2 and rule 3: scored tracks and the coding pass. Pair tracks are compared as reported.
    Used by the watcher (a stop with gaps is an alert). The gate uses track_problems + report shortfall instead."""
    reasons = []
    for name, t in status["tracks"].items():
        if t["expected"] is None:
            continue
        if t["missing"] != 0:
            reasons.append(f"track {name}: missing {t['missing']}")
        if t["ok"] + t["errors"] != t["expected"]:
            reasons.append(f"track {name}: ok+errors {t['ok'] + t['errors']} != expected {t['expected']}")
    coding = status["coding"]
    if coding is None:
        reasons.append("coding absent")
    elif coding["finished"] != coding["total"]:
        reasons.append(f"coding {coding['finished']}/{coding['total']} cases finished")
    return reasons


def _normalize(exclusions):
    """(rows, reasons). A row is {class, case, cause}, stripped. Reasons name what is wrong with the file."""
    rows, reasons, seen = [], [], set()
    for ex in exclusions:
        if not isinstance(ex, dict):
            reasons.append("exclusion needs a non-empty class, case, and cause")
            continue
        raw = [ex.get("class"), ex.get("case"), ex.get("cause")]
        if not all(isinstance(v, str) and v.strip() for v in raw):
            reasons.append("exclusion needs a non-empty class, case, and cause")
            continue
        cls, case, cause = (v.strip() for v in raw)
        if case in seen:
            reasons.append(f"duplicate case id {case}")
        seen.add(case)
        rows.append({"class": cls, "case": case, "cause": cause})
    return rows, reasons


def evaluate(status, report, review_text, exclusions):
    """(ok, reasons, summary). Every failure is listed; nothing stops at the first."""
    reasons = []
    # integration: fail closed; only inactive/failed count as stopped (activating, reloading, unknown or absent do not)
    if status["run"] not in ("inactive", "failed"):
        reasons.append(f"answer service not stopped (RUN {status['run'] or 'unknown'})")
    if status["follow"] not in ("inactive", "failed"):
        reasons.append(f"coding service not stopped (FOLLOW {status['follow'] or 'unknown'})")
    if not status["tracks"]:  # B1: a status with no track lines must not pass the answer check
        reasons.append("no track counts in status")
    # r2 item 3: answered OR excluded. Unanswered answers and unfinished coding cases have no grade record, so they show in
    # the report as class shortfall (items - graded - ungraded - errors) and are counted below with ungraded and errors.
    reasons.extend(track_problems(status))
    classes = []
    if report is None:
        reasons.append("no report yet")
    else:
        classes = report["classes"]
        if not classes:
            reasons.append("report has no Classes table")
        if report["judge_run"] is False:
            reasons.append("no judge run")
        for c in classes:
            if not all(isinstance(c[k], int) for k in ("items", "graded", "ungraded", "errors")):
                reasons.append(f"class {c['class']}: unreadable counts")
                continue
            if "needs judge" in (c["ungraded_note"] or ""):
                reasons.append(f"class {c['class']}: needs judge")
            if c["graded"] + c["ungraded"] + c["errors"] > c["items"]:
                reasons.append(f"class {c['class']}: graded+ungraded+errors {c['graded'] + c['ungraded'] + c['errors']} > items {c['items']}")
    rows, bad = _normalize(exclusions or [])
    reasons.extend(bad)
    by_class = {}
    for row in rows:
        by_class.setdefault(row["class"], []).append(row)
    names = {c["class"] for c in classes if all(isinstance(c[k], int) for k in ("items", "graded", "ungraded", "errors"))}
    for cls in by_class:
        if cls not in names:
            reasons.append(f"exclusion for unknown class {cls}")
    if report is not None:
        for c in classes:
            if not all(isinstance(c[k], int) for k in ("items", "graded", "ungraded", "errors")):
                continue
            shortfall = max(0, c["items"] - c["graded"] - c["ungraded"] - c["errors"])  # unanswered / unfinished
            uncounted = c["ungraded"] + c["errors"] + shortfall
            n = len(by_class.get(c["class"], []))
            if n != uncounted:
                word = "missing exclusions" if n < uncounted else "extra exclusions"
                reasons.append(f"class {c['class']}: {word} ({n} for {uncounted} uncounted)")
        # r3 (finding 1): shortfall only proves coverage if the report's Items counts the full case set. Fail
        # closed when status shows more unanswered/unfinished cases than the report's class shortfall accounts for.
        unanswered = sum(t["missing"] for t in status["tracks"].values()
                         if t["expected"] is not None and isinstance(t["missing"], int) and t["missing"] > 0)
        coding = status["coding"]
        if coding is not None and coding["total"] > coding["finished"]:
            unanswered += coding["total"] - coding["finished"]
        shortfall_total = sum(max(0, c["items"] - c["graded"] - c["ungraded"] - c["errors"]) for c in classes
                              if all(isinstance(c[k], int) for k in ("items", "graded", "ungraded", "errors")))
        if unanswered > shortfall_total:
            reasons.append(f"unanswered cases not visible in report ({unanswered} unanswered or unfinished in status, "
                           f"{shortfall_total} class shortfall in report)")
    if not review_done(review_text):
        reasons.append("review not done")
    summary = {
        "unanswered": sum(max(0, c["items"] - c["graded"] - c["ungraded"] - c["errors"]) for c in classes
                          if all(isinstance(c[k], int) for k in ("items", "graded", "ungraded", "errors"))),
        "items": sum(c["items"] for c in classes if isinstance(c["items"], int)),
        "graded": sum(c["graded"] for c in classes if isinstance(c["graded"], int)),
        "excluded": len(rows),
        "classes": {c["class"]: {"graded": c["graded"], "excluded": len(by_class.get(c["class"], []))}
                    for c in classes if isinstance(c.get("graded"), int)},
        "rows": rows,
    }
    return (not reasons), reasons, summary


SCORE_FIELDS = ("overall_pct", "ci", "sections", "coding", "behavior", "classes", "beside")


def scores_sha256(prime):
    """I1(b): hash of the score fields of an overlay prime2k object. mark-done stores it in gate.scores_sha256 and
    bench_export recomputes it, so editing scores after the gate forces a new gate. coding.total is part of it too.
    classes and beside are included whole, as sections already is. A prime2k object that has neither still hashes;
    the missing keys are null. When the object has a verdict key, that value is part of the hash. A legacy object
    with no verdict key hashes as before."""
    p = prime if isinstance(prime, dict) else {}
    doc = {k: p.get(k) for k in SCORE_FIELDS}
    if "verdict" in p:
        doc["verdict"] = p["verdict"]
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def report_sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _section(raw, name, end):
    start_mark = f"===== P2K-GATE {name} ====="
    end_mark = f"===== P2K-GATE {end} ====="
    a = raw.find(start_mark)
    b = raw.find(end_mark)
    if a < 0 or b < 0 or b < a:
        raise RuntimeError(f"live read missing {start_mark}")
    chunk = raw[a + len(start_mark):b]
    if chunk.startswith("\n"):
        chunk = chunk[1:]
    return chunk


def live_fetch(run, graded, timeout=BOS_TIMEOUT):
    """One read-only call to the benchmark host: service state, p2k status, p2k report, p2k review list."""
    if not NAME_RE.fullmatch(run or "") or not NAME_RE.fullmatch(graded or ""):
        raise ValueError("bad run name")
    p2k = p2k_cmd()
    script = (
        "set +e\n"
        'echo "===== P2K-GATE STATUS ====="\n'
        + state_script(run) +
        f"{p2k} status --name {shlex.quote(run)}\n"
        'echo "===== P2K-GATE REPORT ====="\n'
        f"{p2k} report --name {shlex.quote(graded)}\n"
        'echo "===== P2K-GATE REVIEW ====="\n'
        f"{p2k} review list --name {shlex.quote(graded)}\n"
        'echo "===== P2K-GATE END ====="\n'
    )
    r = bench_transport.run_remote(script, timeout)  # BENCH_REMOTE_CMD; unset = NotConfigured (a RuntimeError)
    if r.returncode != 0 and not r.stdout:
        raise RuntimeError((r.stderr or "").strip()[-400:] or f"live read failed {r.returncode}")
    return {"status": _section(r.stdout, "STATUS", "REPORT"), "report": _section(r.stdout, "REPORT", "REVIEW"),
            "review": _section(r.stdout, "REVIEW", "END")}


def read_status_lines(run, timeout=BOS_TIMEOUT):
    """The status half of the live read (service lines + p2k status). Raises when no tracks come back."""
    if not NAME_RE.fullmatch(run or ""):
        raise ValueError("bad run name")
    p2k = p2k_cmd()
    script = (
        "set +e\n"
        + state_script(run) +
        f"{p2k} status --name {shlex.quote(run)}\n"
    )
    r = bench_transport.run_remote(script, timeout)  # BENCH_REMOTE_CMD; unset = NotConfigured (a RuntimeError)
    if r.returncode != 0 and not r.stdout:
        raise RuntimeError((r.stderr or "").strip()[-400:] or f"status failed {r.returncode}")
    lines = r.stdout.splitlines()
    if not parse_status(lines)["tracks"]:
        raise RuntimeError("no track counts in status")
    return lines


def decide(fetched, exclusions, graded=None):
    status = parse_status(fetched["status"].splitlines())
    report_text = fetched["report"]
    report = parse_report(report_text)
    ok, reasons, summary = evaluate(status, report, fetched["review"], exclusions)
    if graded is not None and report is not None:  # r2 item 4: the report must be the graded run's own
        named = report_run(report_text)
        if named != graded:
            ok, reasons = False, reasons + [f"report is built from grades of {named or 'an unnamed run'}, not {graded}"]
    summary["report_sha256"] = report_sha256(report_text) if report is not None else None
    summary["verdict"] = None
    if report is not None:
        try:
            parsed = V.parse_md(report_text)
        except ValueError as e:
            ok, reasons = False, reasons + [f"report verdict unreadable: {e}"]
        else:
            if parsed is None:
                ok, reasons = False, reasons + ["report has no verdict"]
            else:
                summary["verdict"] = parsed
    return ok, reasons, summary


def format_result(ok, reasons, summary):
    if ok:
        return f"PASS\nitems={summary['items']} graded={summary['graded']} excluded={summary['excluded']}\n"
    return "GATE FAILED\n" + "".join(f"- {r}\n" for r in reasons)


def _exclusion_error(path, graded):
    try:
        return load_exclusions(path, graded), None
    except (OSError, ValueError, json.JSONDecodeError) as e:
        return [], f"exclusions file unreadable: {e}"


def check(run, graded, exclusions_path, fetch):
    rows, err = _exclusion_error(exclusions_path, graded)
    try:
        fetched = fetch(run, graded)
    except Exception as e:
        print(f"could not read live state: {e}")
        return 3
    ok, reasons, summary = decide(fetched, rows, graded)
    if err:
        ok, reasons = False, reasons + [err]
    print(format_result(ok, reasons, summary), end="")
    return 0 if ok else 1


def mark_done(key, run, graded, overlay, exclusions_path, fetch, now=None, runs=None):
    """Check once, and only on PASS write the overlay record. The benchtab lock covers the write only.
    r2 item 4: KEY must be bound to RUN/GRADED in state/prime2k-runs.json; a passing Qwen run cannot mark Flint done."""
    bound = binding_problems(key, run, graded, runs)
    if bound:
        print(format_result(False, bound, {}), end="")
        return 1
    rows, err = _exclusion_error(exclusions_path, graded)
    try:
        fetched = fetch(run, graded)
    except Exception as e:
        print(f"could not read live state: {e}")
        return 3
    ok, reasons, summary = decide(fetched, rows, graded)
    if err:
        ok, reasons = False, reasons + [err]
    if not ok:
        print(format_result(False, reasons, summary), end="")
        return 1
    import benchrun
    import c1k_showcase as SC
    try:
        lock = benchrun.acquire()
    except benchrun.Busy as e:
        print(e)
        return 6
    try:
        path = Path(overlay)
        data = json.loads(path.read_text(encoding="utf-8"))
        model = data.get("models", {}).get(key)
        if not isinstance(model, dict) or not isinstance(model.get("prime2k"), dict):
            print(f"could not write: {key} has no prime2k object")
            return 3
        prime = model["prime2k"]
        if "verdict" not in prime:
            print(format_result(False, ["overlay has no verdict (apply the feed first)"], summary), end="")
            return 1
        refuse = []
        if V.canonical(prime.get("verdict")) != V.canonical(summary.get("verdict")):
            refuse.append("overlay verdict does not match the report")
        refuse.extend(V.problems(prime.get("verdict"), prime))
        if refuse:
            print(format_result(False, refuse, summary), end="")
            return 1
        prime["status"] = "done"
        prime["exclusions"] = [dict(row) for row in summary["rows"]]
        prime["gate"] = {"passed": True, "rule": V.RULE, "run": run, "graded": graded, "checked_at": now or now_iso(),
                         "report_sha256": summary["report_sha256"], "scores_sha256": scores_sha256(prime), "items": summary["items"],
                         "graded_count": summary["graded"], "excluded": summary["excluded"],
                         "unanswered_excluded": summary["unanswered"]}
        SC.write_atomic(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode())
    except Exception as e:
        print(f"could not write: {e}")
        return 3
    finally:
        lock.close()
    print(format_result(True, [], summary), end="")
    return 0


def selftest():
    specs = {
        "run-a-status.txt": "status", "run-b-status.txt": "status", "run-a-report.txt": "report",
        "no-report.txt": "report", "review-done.txt": "review", "review-not-done.txt": "review",
    }
    for name, kind in specs.items():
        path = FIXTURES / name
        if not path.is_file():
            print(f"missing fixture {path}")
            return 3
        text = path.read_text(encoding="utf-8")
        if kind == "status":
            got = parse_status(text.splitlines())
            print(f"{name}: {len(got['tracks'])} tracks coding={got['coding']}")
        elif kind == "report":
            got = parse_report(text)
            print(f"{name}: " + ("no report" if got is None else f"{len(got['classes'])} classes judge_run={got['judge_run']}"))
        else:
            print(f"{name}: review_done={review_done(text)}")
    return 0


def main(argv=None, fetch=None, overlay=None, exclusions=None, now=None, runs=None):
    ap = argparse.ArgumentParser(description="PRIME-2K complete-before-publish gate")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("check")
    c.add_argument("--run", required=True)
    c.add_argument("--graded")
    m = sub.add_parser("mark-done")
    m.add_argument("--key", required=True)
    m.add_argument("--run", required=True)
    m.add_argument("--graded")
    sub.add_parser("selftest")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else 2
    if args.cmd is None:
        ap.print_help()
        return 2
    if args.cmd == "selftest":
        return selftest()
    graded = args.graded or args.run
    fetch = fetch or live_fetch
    exclusions = exclusions if exclusions is not None else EXCLUSIONS
    if args.cmd == "check":
        return check(args.run, graded, exclusions, fetch)
    return mark_done(args.key, args.run, graded, overlay or OVERLAY, exclusions, fetch, now=now, runs=runs)


if __name__ == "__main__":
    sys.exit(main())
