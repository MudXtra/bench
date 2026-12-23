"""Choice 1K Showcase for the table (UNGRADED; suite side: run/showcase.py).
Each build's Details row gets a "Showcase" block: the landing page and the live dashboard the model built, desktop + phone thumbnails
(tap = full image), the dashboard clip (poster + play) and small notes (S1, fix round 2: no page view of the model's HTML). Nothing here feeds a score, verdict or rank.

Data path (same trust rules as choice1k.fetch):
  fetch()   runs REMOTE on the benchmark host: for every run it reads REPORT/choice1k-<run>[-rescore-*]/showcase/showcase.json (newest wins) and
            projects enums, numbers, booleans, file sha256/sizes (each sha re-checked against the file on the benchmark host), console error
            text and the blocked request URLs, every one as written (R6/R7, owner request no-filter rule; C1 option A: only the TCAP/LIST_MAX
            transport bound, with a visible marker). Then it pulls the image/clip/html files it does not have yet,
            by sha256, into a content-addressed cache (state/choice1k-showcase/<sha>.<ext>), re-checking each sha locally.
  load()    the cached projection, re-validated on every read.
  block()   one build's Showcase HTML for its Details row.
  publish_assets(dir)  copies every referenced file to <dir>/c1k-showcase/ (next to the page).
Model HTML is never published in any form (S1, review): no file, no wrapper, no srcdoc. page.html is fetched for the scan only.
R5 (no-filter, owner request, 2026-12-11): nothing is held. The asset check below only REPORTS (scan_report() writes
state/bench-scan-report.json and the exporter logs one line per hit); the operator may put a piece under a hand warning
(state/bench-overlay.json "warnings"), which renders it inside a <details> "Content warning" - shown, never filtered.
fetch() never raises; a failed read keeps the last good data.

Asset scan (was a privacy gate; report-only since R5). A HEURISTIC regex screen. It runs on:
  1. the raw page.html, and decoded forms of it: HTML entities (twice), JS \\x / \\u escapes, %-encoding, String.fromCharCode lists,
     quoted-string concatenation ("bos" + "m5"), and base64 runs (atob payloads);
  2. the RENDERED text the capture recorded (text.json, capture 0.3+): title, innerText of every frame and alt/aria/title/placeholder/
     value attributes, desktop and phone, after settle + scroll. Text a script computes at run time shows up here.
  A piece without a complete text.json is reported as such. Text drawn on a canvas or baked into an image is not seen by either scan."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import bench_paths
import bench_scrub
import bench_transport

STATE = bench_paths.env_path("CHOICE1K_SC_STATE", bench_paths.state("choice1k-showcase.json"))
CACHE = bench_paths.env_path("CHOICE1K_SC_CACHE", bench_paths.state("choice1k-showcase"))
URL_DIR = "c1k-showcase"
SCHEMA = "choice1k-showcase-1"
PIECES = (("landing", "Landing page"), ("dashboard", "Live dashboard"))
# the only files ever read, fetched or published, with their size caps (bytes)
FILES = {"page.html": 2_000_000, "desktop.png": 20_971_520, "phone.png": 20_971_520, "desktop-thumb.jpg": 1_048_576,
         "phone-thumb.jpg": 1_048_576, "clip.mp4": 20_971_520, "poster.jpg": 5_242_880, "text.json": 4_194_304}
EXT = {"page.html": "html", "desktop.png": "png", "phone.png": "png", "desktop-thumb.jpg": "jpg", "phone-thumb.jpg": "jpg",
       "clip.mp4": "mp4", "poster.jpg": "jpg", "text.json": "json"}
SCAN_ONLY = ("page.html", "text.json")  # read and scanned by the privacy gate; never published as files
STATUS = ("ok", "no_output", "unfinished", "not_run")
REASON = ("cut_off", "no_html", "too_large", "endpoint_error")
CAP_STATE = ("ok", "failed", "no_page", "not_run")
FETCH_BUDGET = 60_000_000  # bytes of files pulled per fetch(); the rest comes next hour
SCAN_REPORT = bench_paths.env_path("CHOICE1K_SCAN_REPORT", bench_paths.state("bench-scan-report.json"))
OVERLAY = bench_paths.env_path("BENCH_OVERLAY", bench_paths.state("bench-overlay.json"))

# R9 (no-filter): benchmark output on a page is escaped and wrapped in this marker pair, so a scrub can list hits inside it as
# "benchmark output (shown, not blocked)" and checks everything outside as before. Escaped data cannot contain "<!--", so the marker
# cannot be forged by the data. Text content only, never inside an attribute.
BO, BO_END = "<!--bo-->", "<!--/bo-->"
# C2 (fix round 1): benchmark text may hold any character. Escaping keeps it inert; C0 control characters other than tab/newline/CR
# (and DEL) are drawn as their Unicode Control Pictures (U+2400 block) so they stay visible on the page. The data is unchanged.
_CTRL = {c: 0x2400 + c for c in range(0x20) if c not in (9, 10, 13)} | {0x7f: 0x2421}
def shown(x): return html.escape(str(x)).translate(_CTRL)
def bo(x): return BO + shown(x) + BO_END

# C1 option A (fix round 1): no content caps. Text that already crosses from the benchmark host crosses whole; the only bound is for transport
# safety, where unbounded input could break the fetch: TCAP bytes (UTF-8) per field and LIST_MAX items per list, each with a visible
# marker when it is ever hit. Lone surrogates (not text) become U+FFFD so the page can always be written as UTF-8.
TCAP = 65536
TMARK = f" … truncated at {TCAP // 1024} KB for transport"
LIST_MAX = 10000
def lmark(n): return f"… {n} more not sent (transport bound of {LIST_MAX} items)"
_SURR = re.compile("[\ud800-\udfff]")


def tcap(s):
    """s whole, or cut at TCAP UTF-8 bytes + TMARK. Idempotent: an already-marked value passes unchanged."""
    if not isinstance(s, str): return None
    s = _SURR.sub("�", s)
    b = s.encode("utf-8")
    if len(b) <= TCAP: return s
    if s.endswith(TMARK) and len(b) - len(TMARK.encode()) <= TCAP: return s
    return b[:TCAP].decode("utf-8", "ignore") + TMARK


# CB-4 (fix round 2): the list marker is a structured item, {"omitted": n}, never a string. Every real item is a string (non-strings
# become their JSON text before the bound), so no item can be mistaken for the marker, whatever it says. Renderers show the marker as
# our own text (lshown), outside the benchmark-output markers.
def is_mark(x):
    return isinstance(x, dict) and set(x) == {"omitted"} and isinstance(x["omitted"], int) and not isinstance(x["omitted"], bool) and x["omitted"] >= 1


def tlist(v, keep=lambda x: isinstance(x, str) and x != ""):
    """Every kept item (tcap'd), bounded at LIST_MAX items plus one {"omitted": n} marker. A trailing marker (already cut upstream)
    is carried and its count added to; any other non-kept item, marker-shaped or not, is dropped by keep(). Idempotent."""
    if not isinstance(v, list): return []
    carried = v[-1]["omitted"] if v and is_mark(v[-1]) else 0
    items = [tcap(x) for x in (v[:-1] if carried else v) if keep(x)]
    if len(items) > LIST_MAX: carried += len(items) - LIST_MAX; items = items[:LIST_MAX]
    return items + ([{"omitted": carried}] if carried else [])


def lshown(x, f=None):
    """HTML for one tlist item: the marker as our own visible text, a real item through f (default bo)."""
    if is_mark(x): return f'<span class="c1k-tmark">{html.escape(lmark(x["omitted"]))}</span>'
    return (f or bo)(x)


def lreal(v):
    """The real items of a tlist (the marker removed)."""
    return [x for x in v if not is_mark(x)]


# The same bound, as source for the benchmark host scripts (python3 -I there, so it is sent as text).
REMOTE_TCAP = (f"TCAP = {TCAP}; TMARK = {json.dumps(TMARK)}; LIST_MAX = {LIST_MAX}\n"
               "def tc(s):\n"
               "    b = s.encode('utf-8', 'replace')\n"
               "    return s if len(b) <= TCAP else b[:TCAP].decode('utf-8', 'ignore') + TMARK\n"
               "def tl(v, f):\n"
               "    out = [f(x) for x in v[:LIST_MAX]]\n"
               "    return out + ([{'omitted': len(v) - LIST_MAX}] if len(v) > LIST_MAX else [])\n")

REMOTE = r"""python3 -I - <<'PY'
import glob, hashlib, json, os, re
from urllib.parse import urlsplit
B = "REPORT_DIR"; RUNS = RUNS_JSON; FILES = FILES_JSON
STATUS = STATUS_JSON; REASON = REASON_JSON; CAPS = CAP_STATE_JSON
REMOTE_TCAP_SRCdef num(v, lo=0, hi=1e9): return v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None
def nint(v, lo=0, hi=10**9): return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None
def iso(v): return v if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", v) else None
def strs(v):  # R6/R7 + C1-A: every non-empty string as written, each and the list bounded for transport only (tc/tl)
    return tl([x for x in v if isinstance(x, str) and x], tc) if isinstance(v, list) else []
def piece(d, p, e, present=None):
    # CB-1 (fix round 3): a piece entry that is present but not a dict is a malformed manifest (invalid/transient), not "not run".
    # Fix round 4 : a present JSON null counts as present (only an absent key is "not run").
    if present is None: present = e is not None
    if present and not isinstance(e, dict): return {"status": "not_run", "invalid": "piece"}
    if not isinstance(e, dict): return {"status": "not_run"}
    st = e.get("status") if e.get("status") in STATUS else "not_run"
    g = e.get("gen") if isinstance(e.get("gen"), dict) else {}
    o = {"status": st, "reason": e.get("reason") if e.get("reason") in REASON else None,
         "gen": {"gen_s": num(g.get("gen_s")), "completion_tokens": nint(g.get("completion_tokens")), "reasoning_tokens": nint(g.get("reasoning_tokens")),
                 "recovery_used": g.get("recovery_used") is True},
         "html_bytes": nint(e.get("html_bytes")), "capture": None, "files": {}, "held": []}
    c = e.get("capture") if isinstance(e.get("capture"), dict) else None
    if c is not None:
        hc = c.get("height_capped") if isinstance(c.get("height_capped"), dict) else {}
        o["capture"] = {"state": c.get("state") if c.get("state") in CAPS else "failed",
                        "rendered": c.get("rendered") if isinstance(c.get("rendered"), bool) else None,
                        "console_errors": nint(c.get("console_errors")),
                        "console_first": strs(c.get("console_first")),
                        "blocked": nint(c.get("blocked")),
                        "blocked_urls": strs(c.get("blocked_urls")),
                        "height_capped": {k: hc.get(k) is True for k in ("desktop", "phone")}}
    # CB-1 (fix round 3): a files container that is present but not a dict makes this projection invalid (the previous one is
    # kept locally), never an empty list. An absent "files" key is a piece with no files (e.g. not run).
    if "files" in e and not isinstance(e["files"], dict): o["invalid"] = "files"
    fs = e.get("files") if isinstance(e.get("files"), dict) else {}
    for name, cap in FILES.items():
        f = fs.get(name); path = f"{d}/{p}/{name}"
        # CB-2 (fix round 2): a file that is listed (text.json: present on disk) but cannot be read, is too big or does not match its
        # sha256 right now is "held" (transient), never silently absent; only a file the manifest no longer lists is absent (unlisted).
        if name == "text.json":  # rendered text (capture 0.3+); summarize does not list it, so it is hashed here, next to the page
            if not os.path.lexists(path): continue
            try:
                if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > cap: raise ValueError
                b = open(path, "rb").read(cap + 1)
                if len(b) > cap: raise ValueError
            except Exception: o["held"].append(name); continue
            o["files"][name] = {"sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)}
            continue
        if name not in fs: continue  # explicit unlisting: the manifest no longer names this file
        # CB-1 (fix round 3): listed, but the value is not a dict or the sha256 is missing/malformed: held (previous file stays)
        if not (isinstance(f, dict) and isinstance(f.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", f["sha256"])):
            o["held"].append(name); continue
        try:
            if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > cap: raise ValueError
            b = open(path, "rb").read(cap + 1)
            if len(b) > cap or hashlib.sha256(b).hexdigest() != f["sha256"]: raise ValueError
        except Exception: o["held"].append(name); continue
        o["files"][name] = {"sha256": f["sha256"], "bytes": len(b)}
    return o
out = {}
for run in RUNS:
    best = None
    for d in [f"{B}/choice1k-{run}"] + sorted(glob.glob(f"{B}/choice1k-{run}-rescore-*")):
        tag = os.path.basename(d)[len(f"choice1k-{run}"):].lstrip("-") or "original"
        if not re.fullmatch(r"original|rescore-[A-Za-z0-9-]{1,40}", tag): continue
        try: s = json.load(open(f"{d}/showcase/showcase.json"))
        except Exception: continue
        if not isinstance(s, dict) or s.get("schema") != "choice1k-showcase-1" or not iso(s.get("generated_at")): continue
        if best is None or s["generated_at"] > best[0]: best = (s["generated_at"], s, tag, d)
    if not best: out[run] = None; continue
    # CB-1 (fix round 3): a pieces container that is present but not a dict is an invalid projection, not "no pieces"
    if "pieces" in best[1] and not isinstance(best[1]["pieces"], dict): out[run] = {"invalid": "pieces", "generated_at": best[0], "tag": best[2]}; continue
    ps = best[1].get("pieces") if isinstance(best[1].get("pieces"), dict) else {}
    out[run] = {"generated_at": best[0], "tag": best[2], "pieces": {p: piece(f"{best[3]}/showcase", p, ps.get(p), p in ps) for p in ("landing", "dashboard")}}
print("C1KS " + json.dumps(out, separators=(",", ":")))
PY
"""

# Pulls the listed files (run, tag, piece, name, sha) after re-checking each sha on the benchmark host. One "C1KSF <sha> <base64>" line per file.
REMOTE_FILES = r"""python3 -I - <<'PY'
import base64, hashlib, os, re
B = "REPORT_DIR"; WANT = WANT_JSON; FILES = FILES_JSON
for run, tag, p, name, sha in WANT:
    if name not in FILES or p not in ("landing", "dashboard") or not re.fullmatch(r"[0-9a-f]{64}", sha): continue
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", run) or not re.fullmatch(r"original|rescore-[A-Za-z0-9-]{1,40}", tag): continue
    d = f"{B}/choice1k-{run}" + ("" if tag == "original" else "-" + tag)
    path = f"{d}/showcase/{p}/{name}"
    try:
        if os.path.islink(path) or os.path.getsize(path) > FILES[name]: continue
        b = open(path, "rb").read(FILES[name] + 1)
    except Exception: continue
    if hashlib.sha256(b).hexdigest() == sha: print("C1KSF " + sha + " " + base64.b64encode(b).decode())
PY
"""


def now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _c1k():
    import choice1k
    return choice1k


def remote_script():
    c = _c1k()
    return (REMOTE.replace("REPORT_DIR", c.report_dir()).replace("RUNS_JSON", json.dumps([m[1] for m in c.MODELS]))
            .replace("FILES_JSON", json.dumps(FILES)).replace("STATUS_JSON", json.dumps(list(STATUS))).replace("REASON_JSON", json.dumps(list(REASON)))
            .replace("CAP_STATE_JSON", json.dumps(list(CAP_STATE))).replace("REMOTE_TCAP_SRC", REMOTE_TCAP))


def files_script(want):
    return REMOTE_FILES.replace("REPORT_DIR", _c1k().report_dir()).replace("WANT_JSON", json.dumps(want)).replace("FILES_JSON", json.dumps(FILES))


def run_remote(script, timeout=600):
    r = bench_transport.run_remote(script, timeout)  # BENCH_REMOTE_CMD; unset = NotConfigured (the caller keeps the last good data)
    return r.stdout


# ---------- validation (the same shape again, locally) ----------
def _num(v, lo=0, hi=1e9): return v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None
def _int(v, lo=0, hi=10**9): return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def validate_piece(e):
    if not isinstance(e, dict) or e.get("status") not in STATUS: return {"status": "not_run"}
    g = e.get("gen") if isinstance(e.get("gen"), dict) else {}
    o = {"status": e["status"], "reason": e.get("reason") if e.get("reason") in REASON else None,
         "gen": {"gen_s": _num(g.get("gen_s")), "completion_tokens": _int(g.get("completion_tokens")), "reasoning_tokens": _int(g.get("reasoning_tokens")),
                 "recovery_used": g.get("recovery_used") is True},
         "html_bytes": _int(e.get("html_bytes")), "capture": None, "files": {}, "held": []}
    c = e.get("capture") if isinstance(e.get("capture"), dict) else None
    if c is not None:
        hc = c.get("height_capped") if isinstance(c.get("height_capped"), dict) else {}
        o["capture"] = {"state": c.get("state") if c.get("state") in CAP_STATE else "failed",
                        "rendered": c.get("rendered") if isinstance(c.get("rendered"), bool) else None,
                        "console_errors": _int(c.get("console_errors")),
                        "console_first": tlist(c.get("console_first")),
                        "blocked": _int(c.get("blocked")),
                        # R7: full URLs; a cache written before R7 carries blocked_hosts, read as-is until the next fetch
                        "blocked_urls": tlist(c.get("blocked_urls", c.get("blocked_hosts"))),
                        "height_capped": {k: hc.get(k) is True for k in ("desktop", "phone")}}
    fs = e.get("files") if isinstance(e.get("files"), dict) else {}
    for name, cap in FILES.items():
        f = fs.get(name)
        if isinstance(f, dict) and isinstance(f.get("sha256"), str) and SHA_RE.fullmatch(f["sha256"]) and _int(f.get("bytes"), 1, cap):
            o["files"][name] = {"sha256": f["sha256"], "bytes": f["bytes"]}
    # CB-2: names listed on the benchmark host but unavailable at the last read (transient). A cache written before fix round 2 has none.
    o["held"] = sorted({n for n in e.get("held") if n in FILES}) if isinstance(e.get("held"), list) and all(isinstance(n, str) for n in e["held"]) else []
    return o


def validate(s):
    if not isinstance(s, dict) or not (isinstance(s.get("generated_at"), str) and ISO.fullmatch(s["generated_at"])): return None
    if not (isinstance(s.get("tag"), str) and re.fullmatch(r"original|rescore-[A-Za-z0-9-]{1,40}", s["tag"])): return None
    ps = s.get("pieces") if isinstance(s.get("pieces"), dict) else {}
    return {"generated_at": s["generated_at"], "tag": s["tag"], "pieces": {p: validate_piece(ps.get(p)) for p, _ in PIECES}}


def load():
    runs = {m[0]: m[1] for m in _c1k().MODELS}
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("schema") == 1 and isinstance(d.get("models"), dict):
            out = {}
            for k, v in d["models"].items():
                if k in runs and isinstance(v, dict) and v.get("run") == runs[k]:
                    sv = validate(v.get("showcase"))
                    if sv: out[k] = {"run": runs[k], "showcase": sv}
            return {"schema": 1, "models": out, "last_try": d.get("last_try") if isinstance(d.get("last_try"), str) else None, "last_ok": d.get("last_ok") is True}
    except Exception:
        pass
    return {"schema": 1, "models": {}, "last_try": None, "last_ok": False}


def write_atomic(path, data):
    mkdirs_durable(path.parent)  # review #1: a freshly created state dir is linked durably from its parent too
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
        fsync_dir(path.parent)  # review #1: the new directory entry survives a host crash, not just the file data
    finally:
        try: os.unlink(tmp)
        except FileNotFoundError: pass


def mkdirs_durable(d):
    """mkdir -p, then fsync EVERY ancestor directory (top down, root first) on every call. An existing directory is never assumed to
    be durably linked: an earlier run may have died between its mkdir and the parent fsync . An fsync error
    raises, so the caller never reaches the remote removal."""
    d = Path(d).absolute()
    d.mkdir(parents=True, exist_ok=True)
    for a in reversed(d.parents): fsync_dir(a)  # links d and every ancestor; write_atomic fsyncs d itself after the rename


def fsync_dir(d):
    fd = os.open(str(d), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try: os.fsync(fd)
    finally: os.close(fd)


def cached(sha, name):
    p = CACHE / f"{sha}.{EXT[name]}"
    return p if p.is_file() and not p.is_symlink() else None


def parse(stdout, tag="C1KS "):
    line = next((l for l in (stdout or "").splitlines() if l.startswith(tag)), None)
    if line is None: raise ValueError("no " + tag.strip() + " line")
    d = json.loads(line[len(tag):])
    if not isinstance(d, dict): raise ValueError("not a dict")
    return d


def carry(sv, old, run):
    """CB-2 (fix round 2): a file the benchmark host still lists but could not read/verify this time ("held") keeps the previous projection's
    entry, so a transient failure never reads as deliberate unlisting (the cached file stays published). A file the manifest no
    longer lists is not carried: it goes. Logged on stderr."""
    if not old or old.get("run") != run: return
    for p, _ in PIECES:
        cur, prev = sv["pieces"][p], old["showcase"]["pieces"].get(p) or {}
        for n in cur.get("held") or []:
            if n not in cur["files"] and n in (prev.get("files") or {}):
                cur["files"][n] = dict(prev["files"][n])
                print(f"c1k showcase: {run} {p}/{n} held on the benchmark host (unreadable or changed); the previous file stays", file=sys.stderr)


def invalid(raw):
    """CB-1 (fix round 3): the reason a the benchmark host projection for one run is invalid (malformed pieces/files container or piece entry), else None."""
    if not isinstance(raw, dict): return None
    if raw.get("invalid"): return str(raw["invalid"])
    ps = raw.get("pieces") if isinstance(raw.get("pieces"), dict) else {}
    return next((f"{p}: {v['invalid']}" for p, v in sorted(ps.items()) if isinstance(v, dict) and v.get("invalid")), None)


def fetch(runner=None, files_runner=None):
    """Refresh the projection and pull missing files. Never raises. Returns True when every model was read and every file is cached."""
    data = load(); ok = False; bad_proj = False
    try:
        got = parse((runner or (lambda: run_remote(remote_script(), 120)))())
        for key, run, *_ in _c1k().MODELS:
            if run not in got: continue
            why = invalid(got.get(run))
            if why:  # CB-1: invalid/transient, the previous projection (if any) stays as it is; never read as unlisting
                print(f"c1k showcase: {run} manifest invalid on the benchmark host ({why} container malformed); the previous projection stays", file=sys.stderr)
                bad_proj = True; continue
            sv = validate(got.get(run)) if got.get(run) is not None else None
            if sv:
                carry(sv, data["models"].get(key), run)
                data["models"][key] = {"run": run, "showcase": sv}
            else: data["models"].pop(key, None)  # the benchmark host says there is no showcase for this run (any more)
        ok = True
    except Exception:
        ok = False
    want, size = [], 0
    for key, ent in data["models"].items():
        for p, _ in PIECES:
            for name, f in ent["showcase"]["pieces"][p]["files"].items():
                if not cached(f["sha256"], name) and size + f["bytes"] <= FETCH_BUDGET and [x for x in want if x[4] == f["sha256"]] == []:
                    want.append([ent["run"], ent["showcase"]["tag"], p, name, f["sha256"]]); size += f["bytes"]
    if want:
        try:
            out = (files_runner or (lambda w: run_remote(files_script(w), 600)))(want)
            names = {w[4]: w[3] for w in want}
            for line in out.splitlines():
                if not line.startswith("C1KSF "): continue
                _, sha, b64 = line.split(" ", 2)
                if sha not in names: continue
                b = base64.b64decode(b64, validate=True)
                if hashlib.sha256(b).hexdigest() == sha and len(b) <= FILES[names[sha]]:
                    write_atomic(CACHE / f"{sha}.{EXT[names[sha]]}", b)
        except Exception:
            ok = False
    missing = any(not cached(f["sha256"], n) for e in data["models"].values() for p, _ in PIECES for n, f in e["showcase"]["pieces"][p]["files"].items())
    data["last_try"] = now_iso(); data["last_ok"] = ok and not missing and not bad_proj
    try: write_atomic(STATE, json.dumps(data, separators=(",", ":")).encode())
    except Exception: pass
    return data["last_ok"]


# ---------- the asset check ----------
# The check names the report expects (bench_scrub.ASSET_SCRUB). A pattern file may add other names; every asset entry runs on a page.
ASSET_SCRUB = bench_scrub.ASSET_SCRUB


MAX_DECODED = 8_000_000  # chars of decoded variants scanned per text (bounds the heuristic's work)


def decodings(text):
    """The text plus decoded variants a page could hide our names in (HEURISTIC; see the module doc). Bounded."""
    from urllib.parse import unquote
    out = [text]
    u = html.unescape(html.unescape(text)); out.append(u)
    out.append(re.sub(r"\\x([0-9a-fA-F]{2})|\\u\{([0-9a-fA-F]{1,6})\}|\\u([0-9a-fA-F]{4})",
                      lambda m: _chr(int(m.group(1) or m.group(2) or m.group(3), 16)), u))
    out.append(unquote(u))
    out.append(re.sub(r"""(['"`])\s*\+\s*(['"`])""", "", out[2]))  # "ab" + "cd"  ->  "abcd"
    out.append(" ".join("".join(_chr(int(n)) for n in re.findall(r"\d{1,7}", m.group(1)))
                        for m in re.finditer(r"fromCharCode\s*\(\s*([\d\s,]{1,20000})\)", out[2])))
    b64, total = [], 0
    for m in re.finditer(r"[A-Za-z0-9+/_-]{12,}={0,2}", out[2]):
        t = m.group(0).replace("-", "+").replace("_", "/").rstrip("=")
        try: d = base64.b64decode(t + "=" * (-len(t) % 4)).decode("utf-8")
        except Exception: continue
        b64.append(d); total += len(d)
        if total > 2_000_000: break
    out.append("\n".join(b64))
    n, kept = 0, []
    for x in out:
        if n + len(x) > MAX_DECODED: x = x[:max(0, MAX_DECODED - n)]
        kept.append(x); n += len(x)
    return kept


def _chr(i):
    try: return chr(i)
    except (ValueError, OverflowError): return ""


def asset_hits(text):
    """[(check name, short context)] for every ASSET_SCRUB check the text or a decoded variant hits (first hit per check). Report only."""
    checks = bench_scrub.asset_checks()  # raises ScrubConfigError when the pattern file is not configured
    out = {}
    for v in decodings(text):
        for n, rx in checks:
            if n not in out:
                m = rx.search(v)
                if m: out[n] = " ".join(v[max(0, m.start() - 40):m.end() + 40].split())
    return sorted(out.items())


def asset_problems(text):
    """Names of the asset checks (secret-like strings, internal paths, your own internal names) the text or a decoded variant of it hits (a HEURISTIC
    regex screen). Fictional addresses, ports and emails in a model's page are not ours and are allowed; the page is never part of the
    scrubbed public page."""
    checks = bench_scrub.asset_checks()
    return sorted({n for v in decodings(text) for n, rx in checks if rx.search(v)})


def rendered_strings(data):
    """Every string of a text.json (capture 0.3+), or None when it is missing, malformed or incomplete (truncated / unreadable frame):
    the caller holds the page then (fail closed)."""
    try: d = json.loads(data.decode("utf-8"))
    except Exception: return None
    if not isinstance(d, dict) or d.get("schema") != "choice1k-showcase-text-1" or not isinstance(d.get("views"), dict): return None
    out = []
    for view in ("desktop", "phone"):
        v = d["views"].get(view)
        if not isinstance(v, dict) or v.get("truncated") is not False or v.get("error") or not isinstance(v.get("frames"), list) or not v["frames"]:
            return None
        for fr in v["frames"]:
            if not isinstance(fr, dict): return None
            vals = [fr.get("title"), fr.get("text")] + (fr.get("attrs") if isinstance(fr.get("attrs"), list) else [None])
            if not all(isinstance(x, str) for x in vals): return None
            out.extend(vals)
    return out


def page_problems(page_text, text_json):
    """The asset scan for one piece (R5: report only, never holds). text_json = the bytes of its text.json, or None."""
    probs = [f"page: {n}" for n in asset_problems(page_text)]
    strs = rendered_strings(text_json) if text_json is not None else None
    if strs is None: return probs + ["rendered text missing or incomplete"]
    return probs + [f"rendered: {n}" for n in asset_problems("\n".join(strs))]


def note_ok(s):
    """A note string may go on the page only if every asset and prose check passes on it (so a showcase note can never block the deploy)."""
    return not any(rx.search(s) for _, rx in bench_scrub.note_checks())


# S1 : "View page (scripts off)" is gone. No model-HTML wrapper and no raw page HTML is published
# anywhere (choice tab, bench site, manifests, deploy); page.html and text.json are fetched only for the asset scan (SCAN_ONLY).
# Screenshots and the clip stay.


def piece_assets(key, short, p, title, e):
    """{file name: (url file name, source path)} for one piece: every listed file that is cached, whatever the piece status
    (C3, fix round 1: each file is published on its own). S1 (fix round 2): screenshots, thumbnails, poster and clip only; never the
    model's page or a wrapper around it. Files listed but not cached yet are simply absent (pending_files() names them; they follow
    next hour). R5: never held; the asset scan is reported by scan_report(), not here."""
    fs = e.get("files") or {}
    out = {}
    for name in FILES:
        if name in SCAN_ONLY or name not in fs: continue
        c = cached(fs[name]["sha256"], name)
        if c: out[name] = (c.name, c)
    return out


def pending_files(e):
    """Names of files the piece lists that are not cached yet (transient: the next fetch pulls them)."""
    return sorted({n for n, f in (e.get("files") or {}).items() if n not in SCAN_ONLY and not cached(f["sha256"], n)}
                  | {n for n in (e.get("held") or []) if n not in SCAN_ONLY and n not in (e.get("files") or {})})


def scan_report(sc=None, path=None):
    """R5: run the asset scan on every cached piece and write the hits to state/bench-scan-report.json. Never holds anything.
    Returns one log line per hit (the exporter prints them so the operator can decide on a hand warning)."""
    c = _c1k(); sc = sc or load(); hits, lines = [], []
    for key, _, short, *_ in c.MODELS:
        ent = sc["models"].get(key)
        if not ent: continue
        for p, _t in PIECES:
            fs = ent["showcase"]["pieces"][p]["files"]
            pg = cached(fs["page.html"]["sha256"], "page.html") if "page.html" in fs else None
            if not pg: continue
            found = [("page", n, ctx) for n, ctx in asset_hits(pg.read_bytes().decode("utf-8", "replace"))]
            tj = cached(fs["text.json"]["sha256"], "text.json") if "text.json" in fs else None
            strs = rendered_strings(tj.read_bytes()) if tj else None
            if strs is None: found.append(("rendered", "rendered text missing or incomplete", ""))
            else: found += [("rendered", n, ctx) for n, ctx in asset_hits("\n".join(strs))]
            for where, n, ctx in found:
                hits.append({"key": key, "run": ent["run"], "piece": p, "where": where, "hit": n, "context": ctx[:200]})
                lines.append(f"SHOWCASE SCAN {key}/{p}: {where} {n} (shown; a warning is the operator's call)")
    rep = {"schema": "bench-scan-report-1", "generated_at": now_iso(), "hits": hits}
    try: write_atomic(Path(path) if path else SCAN_REPORT, json.dumps(rep, indent=1).encode())
    except Exception as e: lines.append(f"SHOWCASE SCAN report not written: {e}")
    return lines


def warnings(path=None):
    """{key: {piece: text}} from the hand-maintained overlay (state/bench-overlay.json "warnings"). Bad entries are ignored."""
    try: d = json.loads(Path(path or OVERLAY).read_text(encoding="utf-8"))
    except Exception: return {}
    w = d.get("warnings") if isinstance(d, dict) else None
    if not isinstance(w, dict): return {}
    return {k: {p: t.strip()[:300] for p, t in v.items() if p in dict(PIECES) and isinstance(t, str) and t.strip()}
            for k, v in w.items() if isinstance(k, str) and isinstance(v, dict)}


def all_assets(sc=None):
    """{key: {piece: assets dict}} for every model with a showcase. C3: every status; a dict may be empty (nothing cached)."""
    c = _c1k(); sc = sc or load(); out = {}
    for key, _, short, *_ in c.MODELS:
        ent = sc["models"].get(key)
        if not ent: continue
        out[key] = {p: piece_assets(key, short, p, t, ent["showcase"]["pieces"][p]) for p, t in PIECES}
    return out


def publish_assets(dest_dir, sc=None):
    """SAMPLE/TEST USE ONLY. Published assets go only through the bench exporter.
    Copy every referenced file into <dest_dir>/c1k-showcase/ (content-addressed names; existing files are kept). Returns the names."""
    d = Path(dest_dir) / URL_DIR; d.mkdir(parents=True, exist_ok=True); names = []
    for pieces in all_assets(sc).values():
        for a in pieces.values():
            if not isinstance(a, dict): continue
            for fname, src in a.values():
                t = d / fname; names.append(fname)
                if t.exists(): continue
                write_atomic(t, src if isinstance(src, bytes) else src.read_bytes())
    return sorted(set(names))


# ---------- rendering ----------
E = lambda x: html.escape(str(x))
CSS = (".c1k-sc{position:sticky;left:9px;max-width:min(calc(100vw - 100px),1080px);margin:12px 0 2px;border-top:1px solid var(--line,rgba(255,255,255,.1));padding-top:10px}"
       ".c1k-sc h4{margin:0 0 8px;font-size:13px}.c1k-sc h4 .mut{font-weight:400}"
       ".c1k-scg{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px 22px}"
       ".c1k-scp{margin:0}.c1k-scp figcaption{font-size:13px;font-weight:600;margin:0 0 6px}"
       ".c1k-sct{display:flex;gap:8px;align-items:flex-start;flex-wrap:wrap}"
       ".c1k-sct a{display:block;border:1px solid var(--line2,rgba(255,255,255,.2));border-radius:6px;overflow:hidden;line-height:0}"
       ".c1k-sct a:focus-visible,.c1k-live:focus-visible{outline:2px solid var(--acc,#34d399);outline-offset:2px}"
       ".c1k-sct img{display:block;height:125px;width:auto;background:#fff}"
       ".c1k-scv{display:block;width:100%;max-width:340px;aspect-ratio:16/10;margin-top:8px;border-radius:6px;background:#000}"
       ".c1k-live{display:inline-block;margin-top:8px;font-size:13px;border:1px solid var(--line2,rgba(255,255,255,.2));border-radius:6px;"
       "padding:4px 10px;color:var(--fg,#f7f7f8);text-decoration:none;min-height:24px}"
       ".c1k-scn{font-size:12px;margin:6px 0 0;line-height:1.45}"
       ".c1k-scn code{white-space:pre-wrap;word-break:break-all}"
       ".c1k-warn summary{cursor:pointer;font-size:13px;color:var(--warn,#d29922);margin:0 0 6px}"
       ".c1k-warn summary:focus-visible{outline:2px solid var(--acc,#34d399);outline-offset:2px}")


def _url(fname): return f"{URL_DIR}/{fname}"


def _dur(s):
    if s is None: return None
    s = int(round(s))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s"


def _kb(b): return None if b is None else f"{b / 1024:,.0f} KB" if b >= 1024 else f"{b} B"


def notes(e):
    """Small notes under a piece (no score). Our own words are plain; console text and blocked URLs are benchmark output (R6/R7/R9):
    shown as written, escaped, inside the bo() marker."""
    g, c, bits = e["gen"], e.get("capture"), []
    if e["status"] == "ok" and c:
        if c["state"] != "ok": bits.append("capture failed")
        elif c["rendered"] is not None: bits.append("rendered" if c["rendered"] else "did not render")
        if c["console_errors"] is not None:
            bits.append("no console errors" if c["console_errors"] == 0 else f'{c["console_errors"]} console error{"" if c["console_errors"] == 1 else "s"}')
        if c["blocked"] is not None:
            n = c["blocked"]
            bits.append("no outside requests" if n == 0 else f'{n} outside request{"" if n == 1 else "s"} blocked')
        if any(c["height_capped"].values()): bits.append("page taller than the screenshot cap")
    if e.get("html_bytes") is not None: bits.append(f'{_kb(e["html_bytes"])} HTML')
    if g["gen_s"] is not None: bits.append(f'built in {_dur(g["gen_s"])}')
    if g["completion_tokens"] is not None:
        bits.append(f'{g["completion_tokens"]:,} tokens' + (f' ({g["reasoning_tokens"]:,} thinking)' if g["reasoning_tokens"] else ""))
    if g["recovery_used"]: bits.append("needed the format reminder")
    out = '<p class="mut c1k-scn">' + E(" · ".join(bits)) + "</p>" if bits else ""
    errs = (c or {}).get("console_first") or []
    if errs:
        out += '<p class="mut c1k-scn">First console errors: ' + " | ".join(lshown(x, lambda y: f"<code>{bo(y)}</code>") for x in errs) + "</p>"
    urls = (c or {}).get("blocked_urls") or []
    if urls:
        out += '<p class="mut c1k-scn">Blocked requests: ' + " | ".join(lshown(x, lambda y: f"<code>{bo(y)}</code>") for x in urls) + "</p>"
    return out


NO_OUTPUT = {"cut_off": "no output: cut off at the length limit", "no_html": "no output: no HTML in the reply",
             "too_large": "no output: the file was over the size limit", None: "no output"}


STATUS_TEXT = {"not_run": ("mut", "not run yet"), "unfinished": ("mut", "not finished yet")}


def piece_html(key, short, p, title, e, assets, warning=None):
    """C3 (fix round 1): every status shows every file it has (screenshots, clip; S1 fix round 2: no page view); the status line
    says what the piece is (was: an early return for not_run/unfinished/no_output and for a missing page). C9: with a hand warning,
    everything below the title (status, files and the notes with console text and blocked URLs) is inside the <details>."""
    head = f"<figcaption>{E(title)}</figcaption>"
    assets = assets if isinstance(assets, dict) else {}
    status = ""
    if e["status"] == "no_output": status = f'<p class="warn c1k-scn">{E(NO_OUTPUT.get(e["reason"], "no output"))}</p>'
    elif e["status"] in STATUS_TEXT: status = '<p class="{0} c1k-scn">{1}</p>'.format(*STATUS_TEXT[e["status"]])
    pend = pending_files(e)
    if pend: status += f'<p class="mut c1k-scn">pending fetch: {E(", ".join(pend))}</p>'  # R5: never held; transient
    th = []
    for view, w, label in (("desktop", 200, "desktop"), ("phone", 58, "phone")):
        if f"{view}-thumb.jpg" in assets and f"{view}.png" in assets:
            th.append(f'<a href="{_url(assets[view + ".png"][0])}" target="_blank" rel="noopener">'
                      f'<img src="{_url(assets[view + "-thumb.jpg"][0])}" loading="lazy" decoding="async" width="{w}" height="125" '
                      f'alt="{E(title)} by {E(short)}, {label} screenshot (opens the full image)"></a>')
    for view, label in (("desktop", "desktop"), ("phone", "phone")):  # a full image whose thumbnail is not there: plain link
        if f"{view}.png" in assets and f"{view}-thumb.jpg" not in assets:
            th.append(f'<a class="c1k-live" href="{_url(assets[view + ".png"][0])}" target="_blank" rel="noopener">{label} screenshot</a>')
    for view, label in (("desktop", "desktop"), ("phone", "phone")):  # a thumbnail without its full image: the thumbnail alone
        if f"{view}-thumb.jpg" in assets and f"{view}.png" not in assets:
            th.append(f'<img src="{_url(assets[view + "-thumb.jpg"][0])}" loading="lazy" decoding="async" height="125" '
                      f'alt="{E(title)} by {E(short)}, {label} screenshot (thumbnail)">')
    body = f'<div class="c1k-sct">{"".join(th)}</div>' if th else ('<p class="mut c1k-scn">no screenshots</p>' if e["status"] == "ok" else "")
    if "poster.jpg" in assets and "clip.mp4" not in assets:
        body += f'<img class="c1k-scv" src="{_url(assets["poster.jpg"][0])}" loading="lazy" alt="{E(title)} by {E(short)}, clip poster">'
    if "clip.mp4" in assets:
        poster = f' poster="{_url(assets["poster.jpg"][0])}"' if "poster.jpg" in assets else ""
        body += (f'<video class="c1k-scv" controls muted loop playsinline preload="none"{poster} '
                 f'aria-label="{E(title)} by {E(short)}, 8 second clip"><source src="{_url(assets["clip.mp4"][0])}" type="video/mp4"></video>')
    body = status + body + notes(e)
    if warning:  # section 3 + C9: a hand warning puts ALL the piece output behind a <details>; shown on request, never filtered (no JS)
        body = f'<details class="c1k-warn"><summary>Content warning: {E(warning)} — show</summary>{body}</details>'
    return f'<figure class="c1k-scp">{head}{body}</figure>'


def block(key, short, sc=None, assets=None, warns=None):
    """The Showcase block for one build's Details row."""
    sc = sc or load()
    ent = sc["models"].get(key)
    head = '<h4>Showcase <span class="mut">· two pages the model built from fixed prompts; not scored</span></h4>'
    if not ent:
        return f'<div class="c1k-sc">{head}<p class="mut c1k-scn">not run yet</p></div>'
    assets = assets if assets is not None else all_assets(sc).get(key, {})
    w = (warns if warns is not None else warnings()).get(key, {})
    figs = "".join(piece_html(key, short, p, t, ent["showcase"]["pieces"][p], assets.get(p), w.get(p)) for p, t in PIECES)
    return f'<div class="c1k-sc">{head}<div class="c1k-scg">{figs}</div></div>'
