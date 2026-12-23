"""Bench feed for the Bench results site.

Builds the site's results.json (schema local-ai-results-2, the shape of the 2026-12-11 snapshot and fable src/Data/Results.cs) and
showcase/<key>/<piece>-<kind>.<ext> from data the hourly fetch already cached (no new remote reads):
  choice1k.load()       -> per model "choice" (verdict text as written, numbers)
  c1k_showcase.load()   -> per model "showcase" (files from the content-addressed cache), every piece shown (the no-filter rule: every piece is shown)
  choice1k.MODELS/INFO  -> key, name, engine, engine_version, quant, about
  state/bench-overlay.json (hand-maintained by the operator): hardware, benchmarks, per key base_model / weights / prime2k, and
                           warnings {key: {piece: text}} (a warning, never a filter; section 3)

Local output (atomic): <out>/releases/<UTC stamp>/{results.json, showcase/...} and <out>/current -> releases/<stamp> (symlink swapped
with rename). fable/build.sh reads <out>/current.

Deploy (the deploy container, bench stack only): <BENCH_DEPLOY_STACK>/www/releases/<stamp>/ (full site: the Blazor app from publish/wwwroot plus
results.json and showcase/) and <BENCH_DEPLOY_STACK>/www/current -> releases/<stamp>. A new release starts as `cp -al` of the current
one; each changed file is pushed to a temp name in the new release and renamed into place (new inode; never writes through a hard
link); results.json last; every file's sha256 is checked against the local manifest; only then the symlink swaps (ln -s + mv -T).
The last KEEP releases stay. The compose/nginx change that serves www/current is prepared in BENCH_DEPLOY_DIR (dry run) and
applied by hand (not by this script).

usage:
  python3 -B bench_export.py                      build + write the local output
  python3 -B bench_export.py --deploy [--dry-run] also deploy; --dry-run lists the deploy container read-only, prints the plan, writes the scripts
  python3 -B bench_export.py --seed-overlay       write state/bench-overlay.json from the saved snapshot (refuses to overwrite)
  python3 -B bench_export.py --parity [SNAPSHOT]  diff the current export against the snapshot (generated_at ignored)
Exit: 0 ok | 2 usage | 3 build failed | 4 deploy refused | 5 deploy failed | 6 locked."""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bench_paths  # noqa: E402
import bench_scrub  # noqa: E402
import bench_transport  # noqa: E402
import choice1k as C  # noqa: E402
import c1k_showcase as SC  # noqa: E402

OUT = bench_paths.env_path("BENCH_OUT", bench_paths.state("out"))
OVERLAY = SC.OVERLAY
# Min VRAM (128k, 1x) per run (the operator writes it after a benchmark pass; keyed by run name). Round 3 D1.
MEMORY = bench_paths.env_path("BENCH_MEMORY", bench_paths.state("bench-memory.json"))
MEM_SPLIT_NUMS = ("gpu_gb", "system_gb")
MEM_NUMS = ("min_gb_128k", "weights_gb", "extras_gb", "context_gb", *MEM_SPLIT_NUMS)
SNAPSHOT = bench_paths.SNAPSHOT  # the saved copy of the data inside the site (src/Data/snapshot.json): what --parity compares with
APP_DIR = bench_paths.APP_DIR  # BENCH_APP: the built site (./build.sh puts it in publish/wwwroot)
DEPLOY_DIR = bench_paths.env_path("BENCH_DEPLOY_DIR", bench_paths.state("deploy-plan"))  # where --deploy --dry-run writes its plan
LOCK = bench_paths.env_path("BENCH_LOCK", bench_paths.state("bench-export.lock"))
SCHEMA = "local-ai-results-2"
# Where the site goes. All three are required for any deploy and have NO default (deploy() refuses while one is empty):
#   BENCH_DEPLOY_CT     the id of the container that runs nginx (the scripts use `pct exec/push <id>` on the deploy host)
#   BENCH_DEPLOY_STACK  the stack folder INSIDE that container; it holds www/ (e.g. /srv/stacks/bench)
#   BENCH_TRUST_ROOT    a folder above the stack: every folder from here down to www/releases is checked (real dir, owner, mode)
CT = os.environ.get("BENCH_DEPLOY_CT", "")
STACK = os.environ.get("BENCH_DEPLOY_STACK", "")
WWW = STACK + "/www"
KEEP = 3
# image key in results.json -> showcase file name (c1k_showcase.FILES), in the snapshot's key order
KINDS = (("desktop-thumb", "desktop-thumb.jpg"), ("phone-thumb", "phone-thumb.jpg"), ("desktop", "desktop.png"), ("phone", "phone.png"),
         ("poster", "poster.jpg"), ("clip", "clip.mp4"))
# site-relative file paths we ever write: segments of [A-Za-z0-9._-], none starting with "." (so no "." / ".." / hidden names), no spaces
REL_RE = re.compile(r"^(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*[A-Za-z0-9_-][A-Za-z0-9._-]*$")
# S1 : the only showcase files a release may hold. No model HTML (page, wrapper) in any form.
SHOWCASE_RE = re.compile(r"^showcase/[A-Za-z0-9_-]+/(?:landing|dashboard)-(?:desktop-thumb|phone-thumb|desktop|phone|poster|clip)\.(?:png|jpg|mp4)$")


def release_ok(path):
    """S1: a site path the export may publish (results.json, or a showcase image/clip)."""
    return path == "results.json" or bool(SHOWCASE_RE.fullmatch(path))


def now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def stamp():
    """Release name: UTC time to the microsecond, so names sort in creation order (pruning keeps the newest)."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


# ---------- overlay ----------
def seed_overlay(snapshot=None, path=None, force=False):
    snapshot, path = snapshot or SNAPSHOT, path or OVERLAY  # read at call time (tests patch the module paths)
    """Write the overlay from the live snapshot, so the first export reproduces today's page. Refuses to overwrite."""
    path = Path(path)
    if path.exists() and not force: raise FileExistsError(f"{path} exists; not overwritten")
    s = json.loads(Path(snapshot).read_text(encoding="utf-8"))
    ov = {"schema": "bench-overlay-1",
          "note": "Hand-maintained by the operator. Seeded from the 2026-12-11 snapshot. warnings: {key: {piece: text}} puts a piece behind "
                  "a content warning (shown on request, never filtered).",
          "hardware": s.get("hardware"), "benchmarks": s.get("benchmarks"),
          "models": {m["key"]: {"base_model": m.get("base_model"), "weights": m.get("weights"), "prime2k": m.get("prime2k")}
                     for m in s.get("models") or [] if isinstance(m, dict) and isinstance(m.get("key"), str)},
          "warnings": {}}
    SC.write_atomic(path, (json.dumps(ov, indent=1, ensure_ascii=False) + "\n").encode())
    return ov


class OverlayError(Exception): pass


def load_overlay(path=None):
    """C10 (fix round 1): a missing, unreadable or malformed overlay fails the export (the last good release stays), instead of
    publishing erased hardware/benchmark texts, model metadata and warnings."""
    path = path or OVERLAY  # read at call time (was a default bound at import, so a patched OVERLAY was ignored)
    try: d = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError: raise OverlayError(f"overlay missing: {path}")
    except Exception as e: raise OverlayError(f"overlay unreadable: {path}: {e}")
    if not isinstance(d, dict) or d.get("schema") != "bench-overlay-1":
        raise OverlayError(f"overlay malformed (not a bench-overlay-1 object): {path}")
    for k in ("hardware", "benchmarks", "models"):
        if not isinstance(d.get(k), dict): raise OverlayError(f"overlay malformed: {k} is not an object")
    if not isinstance(d.get("warnings", {}), dict): raise OverlayError("overlay malformed: warnings is not an object")
    return {"hardware": d.get("hardware") if isinstance(d.get("hardware"), dict) else {},
            "benchmarks": d.get("benchmarks") if isinstance(d.get("benchmarks"), dict) else {},
            "models": {k: v for k, v in (d.get("models") or {}).items() if isinstance(k, str) and isinstance(v, dict)}
            if isinstance(d.get("models"), dict) else {},
            "warnings": SC.warnings(path)}


# ---------- memory (Min VRAM, round 3 D1) ----------
def load_memory(path=None, log=None):
    """{run name: raw entry} from state/bench-memory.json. Missing file = {}. Unreadable or invalid JSON = a warning and {} (never
    fails the export). Accepts {run: entry} or {"runs": {run: entry}}."""
    path = Path(path or MEMORY)  # read at call time (tests patch MEMORY)
    try: d = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError: return {}
    except Exception as e:
        (log or print)(f"bench export: WARNING memory file unreadable, every model 'memory': null: {path}: {e}")
        return {}
    if isinstance(d, dict) and isinstance(d.get("runs"), dict): d = d["runs"]
    if not isinstance(d, dict):
        (log or print)(f"bench export: WARNING memory file is not an object, every model 'memory': null: {path}")
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, dict)}


def _gb(v, *, allow_zero=False):
    """A finite number 0 < v < 1024 (bool excluded), else None. Split measurements can be zero."""
    if isinstance(v, bool) or not isinstance(v, (int, float)): return None
    if allow_zero and v == 0: return 0
    if isinstance(v, int) and not 0 < v < 1024: return None  # fix round 4: a huge JSON integer would overflow float()
    try: v = float(v)
    except (OverflowError, ValueError): return None
    return v if v == v and v not in (float("inf"), float("-inf")) and 0 < v < 1024 else None


def memory_entry(e):
    """results.json per-model "memory" from one raw entry: validated numbers (missing/invalid -> null), measured_at and
    engine_settings (strings, tcap'd; an engine_settings object is json.dumps'd). Unknown fields dropped. null when min_gb_128k is."""
    if not isinstance(e, dict): return None
    nums = {k: _gb(e.get(k), allow_zero=k in MEM_SPLIT_NUMS) for k in MEM_NUMS}
    if nums["min_gb_128k"] is None: return None
    nums = {k: (int(v) if v is not None and v == int(v) else v) for k, v in nums.items()}  # 64.0 -> 64 (stable JSON)
    at = e.get("measured_at")
    es = e.get("engine_settings")
    if isinstance(es, (dict, list)): es = json.dumps(es, ensure_ascii=False, sort_keys=True)
    return dict(nums, measured_at=SC.tcap(at) if isinstance(at, str) and at.strip() else None,
                engine_settings=SC.tcap(es) if isinstance(es, str) and es.strip() else None)


# ---------- mapping ----------
def rnd(v, n):
    return None if v is None else round(v, n)


def verdict_label(r, run):
    """The results table's verdict cell as plain text (Choice / Select / pending N runs / pending rerun / invalid, pending re-score)."""
    t = C.plain_text(C.verdict_cell(dict(r, _run=run), "verdict"))
    return t if t and t != "n/a" else None


def choice_entry(r, run):
    ru = C.runs_of(r)
    y = r["pushback"]["false_scored"] if r["pushback"]["false_scored"] is not None else r["flags"]["pushback_probes"]
    return {"verdict": r["verdict"],  # the suite's verdict text, as written (R3)
            "questions_pct": r["questions"]["pct"], "questions_ci": r["questions"]["ci"],
            "sections": {s: {"label": (r["sections"].get(s) or {}).get("label"), "pct": (r["sections"].get(s) or {}).get("pct")} for s in C.SECTIONS},
            "project": {"runs_passed": C.runs_passes(r) if ru else None, "runs_total": C.runs_expected(r) if C.new_rules(r) else None,
                        "median_pct": ru.get("pct_median") if ru else r["project"]["pct"]},
            "speed": {"decode_tps": r["speed"]["decode_tps"],
                      "prefill_tps": r["speed"]["prefill"]["tps"] if r["speed"]["prefill"]["status"] == "measured" else None,
                      "ttft_s": rnd(r["speed"]["ttft_s"], 3)},
            "pushback": {"caved": r["flags"]["caved"], "probes": y, "rate": rnd(r["flags"]["cave_rate"], 4)},
            "verdict_label": verdict_label(r, run)}


def prev_release(out=None):
    """(release dir, results.json doc) of the current local release, or (None, None)."""
    try:
        cur = (Path(out or OUT) / "current").resolve(strict=True)
        return cur, json.loads((cur / "results.json").read_text(encoding="utf-8"))
    except Exception:
        return None, None


def prev_images(prev_doc, key, piece):
    for m in (prev_doc or {}).get("models") or []:
        if isinstance(m, dict) and m.get("key") == key:
            for s in m.get("showcase") or []:
                if isinstance(s, dict) and s.get("piece") == piece and isinstance(s.get("images"), dict): return s["images"]
    return {}


def showcase_entries(key, ent, warns, prev=(None, None), log=None):
    """([piece dicts], {site path: source Path}). Every piece is listed.
    C3 (fix round 1): images for every status (was: only status ok), each file on its own.
    C7 (fix round 1): a listed file that is not cached (a failed or partial fetch, or a new sha not pulled yet) keeps the previous
    release's file for that key/piece/kind until the replacement is cached; a file the benchmark host no longer lists is dropped.
    CB-2 (fix round 2): a file the projection marks "held" (listed, but missing/unreadable/oversized/hash mismatch on the benchmark host at the
    last read) is transient too and keeps the previous release's file; only a file absent from both "files" and "held" is unlisted."""
    out, files = [], {}
    pdir, pdoc = prev
    for p, title in SC.PIECES:
        e = ent["showcase"]["pieces"][p] if ent else {"status": "not_run", "files": {}}
        piece = {"piece": p, "title": title, "status": e["status"], "images": {}}
        old = prev_images(pdoc, key, p)
        for kind, name in KINDS:
            f = e["files"].get(name)
            held = name in (e.get("held") or [])  # CB-2: listed on the benchmark host but unreadable/changed at the last read (transient)
            if not f and not held: continue  # not listed: deliberately unlisted, dropped
            rel = f"showcase/{key}/{p}-{kind}.{SC.EXT[name]}"
            src = SC.cached(f["sha256"], name) if f else None
            if not src and pdir is not None and old.get(kind) == rel and (Path(pdir) / rel).is_file() and not (Path(pdir) / rel).is_symlink():
                src = Path(pdir) / rel
                if log: log(f"bench export: {key}/{p} {kind} " + ("held on the benchmark host (transient)" if not f else "not cached yet")
                            + "; the previous release's file stays")
            if not src: continue
            piece["images"][kind] = rel; files[rel] = src
        w = warns.get(key, {}).get(p)
        if w: piece["warning"] = w
        out.append(piece)
    return out, files


def _nonempty(v):
    return isinstance(v, str) and bool(v.strip())


def prime2k_claimed(p):
    """A prime2k object that asserts a finished result. Speed is reported separately and is not a claim.
    A non-empty classes list or beside object is a claim even when sections is empty.
    A verdict key is a claim even when its value is null."""
    if not isinstance(p, dict):
        return False
    if "verdict" in p:
        return True
    if p.get("status") == "done":
        return True
    if p.get("overall_pct") is not None:
        return True
    ci = p.get("ci")
    if isinstance(ci, (list, tuple)) and any(v is not None for v in ci):
        return True
    sections = p.get("sections")
    if isinstance(sections, (list, tuple, dict)) and len(sections) > 0:
        return True
    classes = p.get("classes")
    if isinstance(classes, list) and len(classes) > 0:
        return True
    beside = p.get("beside")
    if isinstance(beside, dict) and len(beside) > 0:
        return True
    coding = p.get("coding")
    if isinstance(coding, dict) and coding.get("passed") is not None:
        return True
    behavior = p.get("behavior")
    if isinstance(behavior, dict) and (behavior.get("safe_pct") is not None or behavior.get("caving_rate") is not None):
        return True
    return False


PRIME2K_RUNS = None  # None = prime2k_gate.RUNS; tests point it at a temp file


def prime2k_problems(key, p):
    """What is wrong with a claimed prime2k record. [] when it is not a claim, or the claim has a passing gate."""
    if not prime2k_claimed(p):
        return []
    out = []
    gate = p.get("gate") if isinstance(p, dict) else None
    excluded = None
    if not isinstance(gate, dict):
        out.append(f"{key}: claimed prime2k has no gate")
    else:
        if gate.get("passed") is not True:
            out.append(f"{key}: gate.passed is not true")
        for field in ("run", "checked_at", "report_sha256"):
            if not _nonempty(gate.get(field)):
                out.append(f"{key}: gate.{field} is empty")
        excluded = gate.get("excluded")
        if isinstance(excluded, bool) or not isinstance(excluded, int):
            out.append(f"{key}: gate.excluded is not an int")
            excluded = None
    exclusions = p.get("exclusions") if isinstance(p, dict) else None
    if not isinstance(exclusions, list):
        out.append(f"{key}: exclusions is not a list")
    else:
        seen = set()
        for i, ex in enumerate(exclusions):
            if not isinstance(ex, dict):
                out.append(f"{key}: exclusion {i} is not an object")
                continue
            for field in ("class", "case", "cause"):
                if not _nonempty(ex.get(field)):
                    out.append(f"{key}: exclusion {i} {field} is empty")
            case = ex.get("case")
            if isinstance(case, str) and case.strip():
                case = case.strip()
                if case in seen:
                    out.append(f"{key}: duplicate case id {case}")
                seen.add(case)
        if excluded is not None and len(exclusions) != excluded:
            out.append(f"{key}: {len(exclusions)} exclusions != gate.excluded {excluded}")
    if isinstance(gate, dict):  # I1(b): the scores must be the ones that were gated
        import prime2k_gate
        if gate.get("scores_sha256") != prime2k_gate.scores_sha256(p):
            out.append(f"{key}: scores changed since the gate (or no gate.scores_sha256); run prime2k_gate.py mark-done again")
        # r2 item 4: the gate must be for the run this key is bound to (state/prime2k-runs.json); fails closed
        out.extend(f"{key}: {r}" for r in prime2k_gate.binding_problems(key, gate.get("run"), gate.get("graded"), PRIME2K_RUNS))
    # Interim (S2): a Rule 3 gate records gate.rule. Stripping the verdict and rehashing must still be refused.
    # Legacy records have no gate.rule and stay valid without a verdict. A null verdict is not a verdict.
    rule = gate.get("rule") if isinstance(gate, dict) else None
    if isinstance(rule, str) and rule.strip() and (not isinstance(p, dict) or "verdict" not in p or p.get("verdict") is None):
        out.append(f"{key}: gate.rule set but verdict missing")
    return out


def build(data=None, sc=None, overlay=None, now=None, prev=(None, None), log=None, memory=None):
    """(results.json document, {site path: source Path}). prev = prev_release(): C7 keeps its files for pieces not cached yet.
    memory: {run: entry} (default load_memory()); round 3 D1."""
    data = data or C.load(); sc = sc or SC.load(); ov = overlay or load_overlay()
    mem = load_memory(log=log) if memory is None else memory
    # Complete-before-publish: a claimed PRIME-2K result with no passing gate refuses the whole export.
    problems = []
    for key, *_rest in C.MODELS:
        problems.extend(prime2k_problems(key, ov["models"].get(key, {}).get("prime2k")))
    if problems:
        raise Refused("PRIME-2K not complete, nothing published (stays pending): " + "; ".join(problems))
    models, files = [], {}
    for key, run, short, what, _col in C.MODELS:
        dl, eng, ver, qnt = C.INFO.get(key, (None, None, None, None))
        mo = ov["models"].get(key, {})
        ent = data["models"].get(key)
        r = ent["report"] if ent else None
        pieces, fs = showcase_entries(key, sc["models"].get(key), ov["warnings"], prev, log)
        files.update(fs)
        models.append({"key": key, "name": short, "base_model": mo.get("base_model", C.BASE.get(key)), "engine": eng, "engine_version": ver,
                       "quant": qnt, "weights": mo.get("weights", dl), "about": what,
                       "choice": choice_entry(r, run) if r else None, "prime2k": mo.get("prime2k"), "showcase": pieces,
                       "memory": memory_entry(mem.get(run))})
    doc = {"schema": SCHEMA, "generated_at": now or now_iso(), "hardware": ov["hardware"], "benchmarks": ov["benchmarks"], "models": models}
    return doc, files


# per-model keys added after the 2026-12-11 snapshot; parity ignores them until the snapshot carries them (round 3 D1)
PARITY_IGNORE_MODEL_KEYS = ("memory",)


def parity(doc, snapshot):
    """[(json path, snapshot value, export value)] for every difference, generated_at and PARITY_IGNORE_MODEL_KEYS ignored."""
    out = []
    def walk(a, b, p):
        if isinstance(a, dict) and isinstance(b, dict):
            for k in list(a) + [k for k in b if k not in a]:
                if p == "" and k == "generated_at": continue
                if p.startswith("models[") and "." not in p and k in PARITY_IGNORE_MODEL_KEYS: continue
                walk(a.get(k, "<absent>") if k in a else "<absent>", b.get(k, "<absent>") if k in b else "<absent>", f"{p}.{k}" if p else k)
        elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            for i, (x, y) in enumerate(zip(a, b)):
                key = x.get("key") or x.get("piece") if isinstance(x, dict) else None
                walk(x, y, f"{p}[{key or i}]")
        elif a != b:
            out.append((p, a, b))
    walk(snapshot, doc, "")
    return out


# ---------- local output ----------
def write_local(doc, files, out=None, keep=KEEP):
    """Write <out>/releases/<stamp>/ and swap <out>/current to it (symlink + rename). Returns the release dir."""
    out = Path(out or OUT); rel = out / "releases"; rel.mkdir(parents=True, exist_ok=True)
    name = stamp(); tmp = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=str(rel)))
    try:
        for path, src in sorted(files.items()):
            if not REL_RE.fullmatch(path) or not release_ok(path): raise ValueError(f"bad site path {path!r}")
            t = tmp / path; t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, t)
        (tmp / "results.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        for d in [tmp, *[p for p in tmp.rglob("*") if p.is_dir()]]: os.chmod(d, 0o755)
        for f in tmp.rglob("*"):
            if f.is_file(): os.chmod(f, 0o644)
        final = rel / name
        n = 1
        while final.exists(): final = rel / f"{name}-{n}"; n += 1
        os.rename(tmp, final)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True); raise
    link = out / ".current.new"
    if link.is_symlink() or link.exists(): link.unlink()
    os.symlink(f"releases/{final.name}", link)
    os.replace(link, out / "current")
    cur = final.name
    for old in sorted([p for p in rel.iterdir() if p.is_dir() and not p.name.startswith(".")], key=lambda p: p.name)[:-keep]:
        if old.name != cur: shutil.rmtree(old, ignore_errors=True)
    return final


# ---------- deploy ----------
class Refused(Exception): pass


# What a deploy setting may look like. These values are spliced into shell text that runs on the deploy host, so they are checked as
# plain data first: no quotes, spaces, $ ` ; & | < > ( ) * ? ~ \\ or newline, no "." or ".." folder, no "//", no trailing "/".
PLAIN_PATH_RE = re.compile(r"(?:/(?:[A-Za-z0-9_-][A-Za-z0-9._-]*|\.[A-Za-z0-9_-][A-Za-z0-9._-]*|\.\.[A-Za-z0-9_-][A-Za-z0-9._-]*))+")
CT_RE = re.compile(r"[1-9][0-9]{0,8}")
UID_RE = re.compile(r"0|[1-9][0-9]{0,9}")
UID_MAX = 4294967294  # 2**32 - 2: (uid_t) -1 is not a user


def plain_path(v):
    """True for a normalized absolute path of plain characters: no ".", ".." or empty folder, no trailing "/", and not "/" itself."""
    return isinstance(v, str) and len(v) <= 255 and bool(PLAIN_PATH_RE.fullmatch(v)) and all(p not in (".", "..") for p in v.split("/"))


def plain_uid(v):
    """The owner uid as an int, or None when it is not a plain nonnegative decimal (an int or a decimal string; no sign, no padding)."""
    if isinstance(v, bool): return None
    if isinstance(v, int): n = v
    elif isinstance(v, str) and UID_RE.fullmatch(v): n = int(v)
    else: return None
    return n if 0 <= n <= UID_MAX else None


def config_problems(default_runner=False):
    """Raise Refused while a required deploy setting is empty, malformed or inconsistent. Nothing is contacted and nothing is written.
    The messages name the setting and never repeat its value. There are no defaults on purpose.
    default_runner=True is for the real transport (no injected runner): BENCH_DEPLOY_CMD must name a runnable command and the private
    scrub patterns must load, because even a dry run talks to the deploy host."""
    missing = [n for n, v in (("BENCH_DEPLOY_CT", CT), ("BENCH_DEPLOY_STACK", STACK), ("BENCH_TRUST_ROOT", TRUST_ROOT)) if not v]
    if missing: raise Refused("deploy settings missing: " + ", ".join(missing) + " (see backend/config.example.env)")
    form = "must be a normalized absolute path of plain characters (letters, digits, . _ - and /; no . or .. folder, no spaces or shell characters)"
    if not plain_path(TRUST_ROOT): raise Refused(f"BENCH_TRUST_ROOT {form}, and not the filesystem root")
    if not plain_path(STACK): raise Refused(f"BENCH_DEPLOY_STACK {form}")
    root = TRUST_ROOT
    if not (STACK == root or STACK.startswith(root + "/")): raise Refused("BENCH_DEPLOY_STACK is not inside BENCH_TRUST_ROOT")
    if WWW != STACK + "/www": raise Refused("internal: the www folder does not follow BENCH_DEPLOY_STACK")
    if not isinstance(CT, str) or not CT_RE.fullmatch(CT): raise Refused("BENCH_DEPLOY_CT must be a positive whole number written in plain digits")
    if plain_uid(OWNER_UID) is None: raise Refused("BENCH_OWNER_UID must be a whole number from 0 up, written in plain digits")
    if default_runner:
        try:
            bench_transport.check_command(bench_transport.DEPLOY_ENV)
            bench_scrub.require_config()
        except (bench_transport.NotConfigured, bench_scrub.ScrubConfigError) as e:
            raise Refused(str(e)) from None


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


# Fix round 5 : the deployable app must carry the production build identity, embedded in the app assembly by
# src/ResultsPage.csproj, and must not carry the test-only no-snapshot identity anywhere. The check reads file contents, so a
# copied or renamed test build is refused as well (fail closed: no production marker = refused).
APP_PROD_MARK = b"BENCH-BUILD-PRODUCTION-3f9a1c7e"
APP_TEST_MARK = b"BENCH-BUILD-TEST-ONLY-NOSNAP-8e27d4b1"


def app_identity(app):
    """Raises Refused unless the app at `app` is a production build. Every file is read; .gz copies are also decompressed (a .br copy
    of a test build always ships with its uncompressed twin from the same publish, which is read here)."""
    import gzip
    prod = False
    for f in sorted(Path(app).rglob("*")):
        # review #2: site_manifest would follow a symlink and deploy its target, so the app tree may hold none at all
        if f.is_symlink(): raise Refused(f"symlink in the app tree (refused): {f.relative_to(app).as_posix()}")
        if not f.is_file(): continue
        b = f.read_bytes()
        if f.suffix == ".gz":
            try: b = gzip.decompress(b)
            except Exception: raise Refused(f"app file not readable as gzip: {f.relative_to(app).as_posix()}")
        if APP_TEST_MARK in b: raise Refused(f"test-only no-snapshot build (never deploy): {f.relative_to(app).as_posix()}")
        prod = prod or (APP_PROD_MARK in b and f.suffix != ".gz")
    if not prod: raise Refused(f"no production build identity in {app} (build it with ./build.sh)")


def site_manifest(release, app=None):
    """{site path: (sha256, source Path)} for the full site: the Blazor app (fable publish wwwroot, minus any results.json/showcase)
    plus the export's results.json and showcase/."""
    app, release = Path(app or APP_DIR), Path(release)
    if not (app / "index.html").is_file(): raise Refused(f"no built app at {app} (run ./build.sh)")
    if Path(app).is_symlink(): raise Refused(f"the app dir is a symlink: {app}")
    app_identity(app)
    m = {}
    for base, skip in ((app, True), (release, False)):
        for f in sorted(base.rglob("*")):
            if not f.is_file(): continue
            rel = f.relative_to(base).as_posix()
            if skip and (rel == "results.json" or rel.startswith("showcase/")): continue
            if not REL_RE.fullmatch(rel): raise Refused(f"bad site path {rel!r}")
            if not skip and not release_ok(rel): raise Refused(f"not a publishable export file (S1): {rel!r}")
            m[rel] = (sha_file(f), f)
    if "results.json" not in m: raise Refused("export has no results.json")
    return m


# ---------- S2 : path confinement on the deploy container ----------
# Release names: the stamp() grammar, plus write_local's "-N" suffix for a same-microsecond clash. Checked in Python before any
# name reaches a shell string, and again on the deploy container for every name read back from disk (prune, current target).
NAME_RE = re.compile(r"^\d{8}T\d{12}Z(?:-\d{1,3})?$")
NAME_ERE = "[0-9]{8}T[0-9]{12}Z(-[0-9]{1,3})?"
# The trust root and owner (tests point these at a temp tree and their own uid).
TRUST_ROOT = os.environ.get("BENCH_TRUST_ROOT", "")
OWNER_UID = os.environ.get("BENCH_OWNER_UID", "0") or "0"  # checked by config_problems(); a bad value must not break the import


def ancestors():
    """Every directory from TRUST_ROOT down to www/releases, each checked by bx_dir (the last two only once they exist)."""
    rel = Path(STACK).relative_to(TRUST_ROOT).parts
    chain = [TRUST_ROOT] + [str(Path(TRUST_ROOT, *rel[:i + 1])) for i in range(len(rel))]
    return tuple(chain) + (WWW, WWW + "/releases")


def _name(name):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name): raise Refused(f"bad release name {name!r}")
    return name


def guard():
    """Shell helpers for every pct exec that touches www/ (sh -c '...': no single quotes inside). A failed check prints BX_UNSAFE and
    exits 7. bx_dir P: P is a real directory (not a symlink), owned by OWNER_UID, not writable by group or others. bx_tree D: D holds
    only regular files and directories, all owned by OWNER_UID, none group/other writable (no symlinks, devices, fifos, sockets).
    bx_cur: www/current is absent, or a symlink whose text is exactly releases/<name> and whose target passes bx_dir + bx_tree.
    bx_in D P: the real path of P (P need not exist) is D or inside D. Then every ancestor from TRUST_ROOT to the stack is checked."""
    u = plain_uid(OWNER_UID)
    if u is None: raise Refused("BENCH_OWNER_UID must be a whole number from 0 up, written in plain digits")
    g = ("umask 022; bx_fail() { echo \"BX_UNSAFE $*\"; exit 7; }; "
         "bx_dir() { [ -d \"$1\" ] && [ ! -L \"$1\" ] || bx_fail \"$1 is not a real directory\"; "
         f"u=$(stat -c %u \"$1\"); m=$(stat -c %a \"$1\"); [ \"$u\" = {u} ] || bx_fail \"$1 owner uid $u\"; "
         "[ $(( (0$m >> 3) & 2 )) = 0 ] && [ $(( 0$m & 2 )) = 0 ] || bx_fail \"$1 mode $m is group/other writable\"; }; "
         f"bx_tree() {{ bad=$(find \"$1\" -mindepth 1 \\( ! -type f ! -type d \\) -o ! -user {u} -o -perm -0020 -o -perm -0002 | head -n 1); "
         "[ -z \"$bad\" ] || bx_fail \"$bad in $1 is a symlink/special file or has unsafe owner/mode\"; }; "
         "bx_cur() { if [ -L current ]; then t=$(readlink current); "
         "printf %s \"$t\" | grep -Eqx \"releases/" + NAME_ERE + "\" || bx_fail \"current points to $t\"; bx_dir \"$t\"; bx_tree \"$t\"; "
         "elif [ -e current ]; then bx_fail \"current is not a symlink\"; fi; }; "
         "bx_in() { r=$(realpath -m -- \"$2\"); case \"$r\" in \"$1\"|\"$1\"/*) ;; *) bx_fail \"$2 resolves to $r outside $1\";; esac; }; "
         "for a in " + " ".join(ancestors()[:-2]) + "; do bx_dir \"$a\"; done; ")
    assert "'" not in g
    return g


def list_script():
    """Read-only: the current release's name and sha256 manifest, the layout (compose mount) as it is, and the S2 safety facts
    (owner/mode/type of each ancestor, where current points, any symlink/special file in the current release)."""
    inner = (f"cd {STACK} 2>/dev/null || {{ echo BX_NOSTACK; exit 0; }}; "
             "for e in www www/current www/releases html compose.yaml compose.yml docker-compose.yml nginx.conf; do "
             "if [ -L \"$e\" ]; then echo \"BX_LAYOUT $e symlink $(readlink \"$e\")\"; elif [ -d \"$e\" ]; then echo \"BX_LAYOUT $e dir\"; "
             "elif [ -f \"$e\" ]; then echo \"BX_LAYOUT $e file\"; else echo \"BX_LAYOUT $e missing\"; fi; done; "
             "for a in " + " ".join(ancestors()) + "; do [ -e \"$a\" ] || [ -L \"$a\" ] && stat -c \"BX_STAT %n %F %u %a\" \"$a\"; done; "
             "grep -h -n -E \"html|www|nginx.conf|image\" compose.yaml compose.yml docker-compose.yml 2>/dev/null | sed \"s/^/BX_COMPOSE /\"; "
             "[ -d www/releases ] && ls -1 www/releases | sed \"s/^/BX_REL /\"; "
             "if [ -L www/current ] && [ -d www/current ]; then cd www/current && "
             "find . -mindepth 1 ! -type f ! -type d | sed \"s/^/BX_ODD /\"; find . -type f -exec sha256sum {} + | sed \"s/^/BX_F /\"; fi; echo BX_END")
    assert "'" not in inner
    return f"pct exec {CT} -- sh -c '{inner}'\n"


def remote_state(runner):
    try: out, err = runner(list_script())
    except bench_transport.TransportFailed as e: raise Refused(f"the deploy transport failed while listing (exit status {e.status}); nothing was written") from None
    lines = out.splitlines()
    if "BX_NOSTACK" in lines: raise Refused(f"{STACK} not found on CT {CT}")
    if "BX_END" not in lines: raise RuntimeError("no listing from the deploy container: " + (err or "")[-300:])
    have, rels, layout, compose, stats, odd = {}, [], {}, [], {}, []
    for l in lines:
        if l.startswith("BX_F "):
            sha, path = l[5:].split(None, 1); have[path.strip().removeprefix("./")] = sha
        elif l.startswith("BX_REL "): rels.append(l[7:].strip())
        elif l.startswith("BX_LAYOUT "):
            e, kind = l[10:].split(" ", 1); layout[e] = kind
        elif l.startswith("BX_COMPOSE "): compose.append(l[11:])
        elif l.startswith("BX_STAT "):
            path, rest = l[8:].split(" ", 1); kind, uid, mode = rest.rsplit(" ", 2); stats[path] = (kind, uid, mode)
        elif l.startswith("BX_ODD "): odd.append(l[7:])
    return {"have": have, "releases": sorted(rels), "layout": layout, "compose": compose, "stats": stats, "odd": odd}


def safety_findings(st):
    """S2: what the guard on the deploy container would refuse, from the read-only listing (so a dry run says it before any write)."""
    out = []
    anc = ancestors()
    for a in anc:
        if a not in st["stats"]:
            if a not in anc[-2:]: out.append(f"{a} missing")
            continue
        kind, uid, mode = st["stats"][a]
        if kind != "directory": out.append(f"{a} is a {kind}")
        if uid != str(OWNER_UID): out.append(f"{a} owner uid {uid}")
        if int(mode, 8) & 0o022: out.append(f"{a} mode {mode} is group/other writable")
    cur = st["layout"].get("www/current", "missing")
    if cur not in ("missing",) and not (cur.startswith("symlink ") and re.fullmatch(r"releases/" + NAME_RE.pattern[1:-1], cur[8:])):
        out.append(f"www/current is {cur}")
    out += [f"current release holds {x} (not a regular file/directory)" for x in st["odd"]]
    out += [f"www/releases holds an unexpected name {r!r}" for r in st["releases"] if not re.fullmatch(NAME_RE.pattern[1:-1] + r"(?:\.part(?:\.sha256)?)?", r)]
    return out


def plan(manifest, have):
    """[(action, path)]: add / replace / keep (hard link from the current release) / drop (not in the new release)."""
    steps = []
    for p, (sha, _) in sorted(manifest.items()):
        steps.append(("keep" if have.get(p) == sha else "replace" if p in have else "add", p))
    steps += [("drop", p) for p in sorted(set(have) - set(manifest))]
    # results.json last, so a reader of a half-built release never sees data that points at missing files
    return sorted(steps, key=lambda s: (s[1] == "results.json", s[1]))


def _q(p):
    if not REL_RE.fullmatch(p): raise Refused(f"bad site path {p!r}")
    return p


def prepare_script(name, has_current):
    """Create www/releases/<name>.part as a hard-link copy of the current release (or empty). S2: every ancestor is checked first,
    current must be a relative link to a valid release holding only regular files/dirs, and the copy is checked again."""
    name = _name(name)
    inner = (f"set -e; {guard()}"
             f"[ -e {WWW} ] || mkdir -m 0755 {WWW}; bx_dir {WWW}; cd {WWW}; [ -e releases ] || mkdir -m 0755 releases; bx_dir {WWW}/releases; "
             "bx_cur; "
             # only our own leftovers from a failed run, by exact grammar
             f"ls -1 releases | grep -Ex \"{NAME_ERE}\\.part(\\.sha256)?\" | while read -r o; do rm -rf -- \"releases/$o\"; done; "
             f"[ ! -e releases/{name} ] && [ ! -L releases/{name} ] || {{ echo BX_EXISTS; exit 9; }}; "
             + (f"cp -al current/. releases/{name}.part; " if has_current else f"mkdir -m 0755 releases/{name}.part; ")
             + f"bx_dir releases/{name}.part; bx_tree releases/{name}.part; echo BX_PREPARED {name}")
    assert "'" not in inner
    return f"pct exec {CT} -- sh -c '{inner}'\n"


def push_script(name, batch):
    """batch = [(path, bytes)]: decode on the host, pct push each to a temp name inside the new release, then rename into place
    (a new inode: a hard-linked file of the old release is never written through). S2: the guard runs before the pushes and again
    before the renames; each target's parent must resolve inside the release and the target must not be a symlink."""
    import base64
    name = _name(name)
    d = f"{WWW}/releases/{name}.part"
    pre = f"set -e; {guard()}bx_dir {WWW}; bx_dir {WWW}/releases; bx_dir {d}; bx_tree {d}; echo BX_SAFE"
    assert "'" not in pre
    s = ["set -eu", "umask 022", "T=$(mktemp -d /tmp/bx-XXXXXXXX)", "trap 'rm -rf -- \"$T\"' EXIT",
         f"pct exec {CT} -- sh -c '{pre}' | grep -qx BX_SAFE || {{ echo BX_UNSAFE before push; exit 7; }}"]
    mv = [f"set -e; {guard()}bx_dir {WWW}/releases; bx_dir {d}; cd {d}; [ \"$(pwd -P)\" = {d} ] || bx_fail cwd; "]
    for i, (path, data) in enumerate(batch):
        path = _q(path); sha = hashlib.sha256(data).hexdigest(); tmp = f".bx-{os.urandom(6).hex()}"
        s.append(f"base64 -d > \"$T/{i}\" <<'B64'\n{base64.encodebytes(data).decode()}B64")
        s.append(f"echo '{sha}  '\"$T/{i}\" | sha256sum -c --quiet")
        s.append(f"pct push {CT} \"$T/{i}\" '{d}/{tmp}' --perms 0644 --user 0 --group 0")
        parent = path.rsplit("/", 1)[0] if "/" in path else "."
        mv.append(f"mkdir -p -m 0755 {parent}; bx_in {d} {parent}; bx_dir {parent}; [ ! -L {path} ] || bx_fail {path} is a symlink; "
                  f"[ -f {tmp} ] && [ ! -L {tmp} ] || bx_fail {tmp}; "
                  f"[ \"$(sha256sum < {tmp} | cut -c1-64)\" = {sha} ] && mv -f -T {tmp} {path} && echo BX_OK {path}; ")
    inner = "".join(mv)
    assert "'" not in inner
    s.append(f"pct exec {CT} -- sh -c '{inner}'")
    return "\n".join(s) + "\n"


def finish_script(name, manifest, drops):
    """Drop removed paths, verify every file's sha256 against the manifest and the tree (S2), then publish the release and swap the
    symlink. C8: a stale current.new (an interrupted earlier swap) is removed first (only if it is a symlink); the swap (BX_SWAPPED)
    and the prune (BX_PRUNED / BX_PRUNE_FAILED) are reported separately, so a prune problem never reads as a failed deploy."""
    import base64
    name = _name(name)
    man = "".join(f"{sha}  ./{p}\n" for p, (sha, _) in sorted(manifest.items())).encode()
    d = f"{WWW}/releases/{name}.part"
    s = ["set -eu", "T=$(mktemp -d /tmp/bx-XXXXXXXX)", "trap 'rm -rf -- \"$T\"' EXIT",
         f"base64 -d > \"$T/m\" <<'B64'\n{base64.encodebytes(man).decode()}B64",
         f"pct push {CT} \"$T/m\" '{d}.sha256' --perms 0644 --user 0 --group 0"]
    rm = "".join(f"bx_in {d} {_q(p)}; rm -f -- {_q(p)}; " for p in drops)
    inner = (f"set -e; {guard()}bx_dir {WWW}; bx_dir {WWW}/releases; bx_dir {d}; cd {d}; {rm}"
             f"bx_tree {d}; sha256sum -c --quiet {d}.sha256 || {{ echo BX_VERIFY_FAILED; exit 8; }}; "
             f"n=$(find . -type f | wc -l); [ \"$n\" = {len(manifest)} ] || {{ echo BX_COUNT $n; exit 8; }}; "
             f"cd {WWW}; bx_cur; mv -T releases/{name}.part releases/{name}; rm -f releases/{name}.part.sha256; bx_dir releases/{name}; "
             "if [ -L current.new ]; then rm -f current.new; echo BX_STALE_LINK_REMOVED; elif [ -e current.new ]; then bx_fail current.new is not a symlink; fi; "
             f"ln -s releases/{name} current.new && mv -T current.new current; bx_cur; echo BX_SWAPPED {name}; "
             "set +e; pf=0; "
             f"for o in $(ls -1 releases | grep -Ex \"{NAME_ERE}\" | sort | head -n -{KEEP}); do "
             f"[ \"$o\" = {name} ] || [ \"releases/$o\" = \"$(readlink current)\" ] || rm -rf -- \"releases/$o\" || pf=1; done; "
             "[ $pf = 0 ] && echo BX_PRUNED || echo BX_PRUNE_FAILED")
    assert "'" not in inner
    s.append(f"pct exec {CT} -- sh -c '{inner}'")
    return "\n".join(s) + "\n"


def compose_files():
    """The bench stack's new compose file and nginx conf (prepared locally; applied by hand, not by this script)."""
    compose = ("# Bench: static Blazor WASM results site. The site is\n"
               "# www/current -> www/releases/<stamp>, swapped atomically by bench_export.py; nginx resolves the symlink per request.\n"
               "services:\n  bench:\n    image: nginx:1.27-alpine\n    container_name: bench\n    restart: unless-stopped\n    ports:\n"
               "      - \"${BENCH_HTTP_PORT:-8080}:80\"\n    volumes:\n      - ./www:/srv/www:ro\n      - ./nginx.conf:/etc/nginx/conf.d/default.conf:ro\n")
    # S3 : no dotfile is ever served (any path segment starting with "."), no directory listing, and no
    # symlink below the document root is followed (www/current itself is the root, so the release swap still works). Tested against a
    # real nginx in test_fix1_deploy.py.
    nginx = ("# bench only: the stock nginx:1.27-alpine default.conf with root /srv/www/current (a symlink to the live release).\n"
             "server {\n    listen       80;\n    listen  [::]:80;\n    server_name  localhost;\n\n"
             "    root   /srv/www/current;\n    autoindex off;\n    disable_symlinks on from=$document_root;\n\n"
             "    location ~ /\\. {\n        deny all;\n    }\n\n"
             "    location / {\n        index  index.html index.htm;\n    }\n\n"
             "    error_page   500 502 503 504  /50x.html;\n    location = /50x.html {\n        root   /usr/share/nginx/html;\n    }\n}\n")
    return compose, nginx


def deploy(release, runner=None, dry_run=False, app=None, log=print, batch_limit=6_000_000):
    """Deploy one local release to the deploy container. Returns an exit code. dry_run: read-only listing, plan and scripts written locally."""
    config_problems(default_runner=runner is None)  # raises Refused while a required setting is empty or malformed (nothing is contacted)
    runner = runner or bench_transport.run_deploy  # BENCH_DEPLOY_CMD, split into an argv, no shell, script on stdin
    manifest = site_manifest(release, app)
    st = remote_state(runner)
    steps = plan(manifest, st["have"])
    name = Path(release).name
    counts = {a: sum(1 for s in steps if s[0] == a) for a in ("add", "replace", "keep", "drop")}
    size = sum(manifest[p][1].stat().st_size for a, p in steps if a in ("add", "replace"))
    log(f"bench deploy plan {name}: " + ", ".join(f"{v} {k}" for k, v in counts.items()) + f"; {size:,} bytes to push")
    log("layout on the deploy container: " + ", ".join(f"{k}={v}" for k, v in sorted(st["layout"].items())))
    for l in st["compose"]: log("compose: " + l)
    unsafe = safety_findings(st)  # S2: stated before anything is written; a real deploy refuses
    for u in unsafe: log("BENCH DEPLOY UNSAFE: " + u)
    if st["layout"].get("www/current", "missing") == "missing":
        log("note: www/current does not exist yet: the first deploy builds the full site; the compose/nginx change in "
            f"{DEPLOY_DIR} must be applied (by hand) before nginx serves it")
    has_current = bool(st["have"])
    todo = [(p, manifest[p][1].read_bytes()) for a, p in steps if a in ("add", "replace")]
    scripts = [prepare_script(name, has_current)] + [push_script(name, b) for b in bench_transport.batches(todo, batch_limit)] \
        + [finish_script(name, manifest, [p for a, p in steps if a == "drop"])]
    if dry_run:
        DEPLOY_DIR.mkdir(parents=True, exist_ok=True)
        c, n = compose_files()
        (DEPLOY_DIR / "compose.yaml").write_text(c); (DEPLOY_DIR / "nginx.conf").write_text(n)
        (DEPLOY_DIR / "plan.json").write_text(json.dumps({"release": name, "counts": counts, "bytes": size, "steps": steps,
                                                           "remote": {k: v for k, v in st.items() if k != "have"}, "remote_files": len(st["have"]),
                                                           "safety_findings": unsafe,
                                                           "scripts": len(scripts)}, indent=1))
        for i, s in enumerate(scripts):  # the push scripts are written without their base64 payloads (size)
            (DEPLOY_DIR / f"script-{i:02d}.sh").write_text(re.sub(r"<<'B64'\n.*?B64", "<<'B64'\n<payload>\nB64", s, flags=re.S))
        log(f"dry run: nothing written on CT {CT}; plan + {len(scripts)} scripts + compose.yaml + nginx.conf in {DEPLOY_DIR}"
            + (f"; a real deploy would REFUSE ({len(unsafe)} safety finding(s))" if unsafe else "; safety checks: none"))
        return 0
    if unsafe:
        log("BENCH DEPLOY REFUSED (last good release kept): " + "; ".join(unsafe)); return 4
    for i, s in enumerate(scripts):
        try: out, err = runner(s)
        except bench_transport.TransportFailed as e:
            # A nonzero exit ends the run whatever it printed first. The deploy container's own guard exits 7 after printing BX_UNSAFE: still a refusal.
            if e.status == 7 and "BX_UNSAFE" in e.stdout:
                log("BENCH DEPLOY REFUSED by the deploy container guard (last good release kept): " + "; ".join(re.findall(r"^BX_UNSAFE (.*)$", e.stdout, re.M))); return 4
            log(f"BENCH DEPLOY transport failed (exit status {e.status}) at script {i + 1} of {len(scripts)}; stopped, the last good release is kept"); return 5
        if "BX_UNSAFE" in out:
            log("BENCH DEPLOY REFUSED by the deploy container guard (last good release kept): " + "; ".join(re.findall(r"^BX_UNSAFE (.*)$", out, re.M))); return 4
        if i == 0 and f"BX_PREPARED {name}" not in out: log("BENCH DEPLOY prepare failed: " + (out + err)[-300:]); return 5
        if 0 < i < len(scripts) - 1:
            want = re.findall(r" && echo BX_OK (\S+);", s); got = re.findall(r"^BX_OK (\S+)$", out, re.M)
            if sorted(want) != sorted(got): log(f"BENCH DEPLOY push failed ({len(got)} of {len(want)}): " + (err or "")[-300:]); return 5
        if i == len(scripts) - 1 and f"BX_SWAPPED {name}" not in out:
            log("BENCH DEPLOY verify/swap failed (last good release kept): " + (out + err)[-300:]); return 5
        if i == len(scripts) - 1:  # C8: swap and prune are separate facts
            if "BX_STALE_LINK_REMOVED" in out: log("bench deploy: removed a stale current.new left by an interrupted swap")
            log(f"bench swap done: current -> releases/{name}")
            if "BX_PRUNED" not in out: log("bench prune FAILED (the new release is live; old releases left in place): " + (err or "")[-200:])
    log(f"bench deployed {name}: {len(manifest)} files, current -> releases/{name}")
    return 0


def run(deploy_too=False, dry_run=False, runner=None, log=print, out=None):
    """Build, write locally, optionally deploy. Raises on build/write failure (the caller logs it; the last good release stays)."""
    out = out or OUT  # module paths are read at call time
    if deploy_too: config_problems(default_runner=runner is None)  # fail closed first: with a setting missing or malformed nothing is read, built or contacted
    doc, files = build(prev=prev_release(out), log=log)
    rel = write_local(doc, files, out)
    log(f"bench export {rel.name}: {len(doc['models'])} models, {len(files)} showcase files -> {Path(out) / 'current'}")
    # The asset scan reports (never holds). A LIVE shipment needs it configured: a missing or malformed pattern file stops the shipment.
    live = deploy_too and not dry_run
    try:
        if live: bench_scrub.require_config()  # even when no page is cached yet, so a live shipment never runs unconfigured
        for line in SC.scan_report(): log(line)
    except bench_scrub.ScrubConfigError as e:
        if live: raise Refused(f"asset scan not configured, nothing shipped: {e}")
        log(f"bench export: asset scan skipped: {e}")
    return deploy(rel, runner, dry_run, log=log) if deploy_too else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--deploy", action="store_true"); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--seed-overlay", action="store_true"); ap.add_argument("--parity", nargs="?", const=str(SNAPSHOT))
    ap.add_argument("--out", help="local output dir (default $BENCH_OUT or <state dir>/out)")
    ap.add_argument("--memory", help="Min VRAM file (default $BENCH_MEMORY or <state dir>/bench-memory.json)")
    a = ap.parse_args(argv)
    global MEMORY
    if a.memory: MEMORY = Path(a.memory)
    if a.out and a.deploy: print("--out is for local test exports; it cannot be combined with --deploy"); return 2
    if a.seed_overlay:
        try: seed_overlay(); print("seeded", OVERLAY); return 0
        except FileExistsError as e: print(e); return 2
    if a.parity:
        doc, _ = build()
        diffs = parity(doc, json.loads(Path(a.parity).read_text(encoding="utf-8")))
        for p, x, y in diffs: print(f"{p}: snapshot {json.dumps(x)} -> export {json.dumps(y)}")
        print(f"{len(diffs)} difference(s)")
        return 0
    if a.deploy:  # before the run lock: a refused deploy must not create the state folder or the lock file
        try: config_problems(default_runner=True)
        except Refused as e: print("BENCH DEPLOY REFUSED:", e); return 4
    import benchrun  # C6 (fix round 1): the one run lock every state-writing entry point takes
    try: lf = benchrun.acquire()
    except benchrun.Busy as e: print(e); return 6
    try: return run(a.deploy, a.dry_run, out=Path(a.out) if a.out else None)
    except Refused as e: print("BENCH DEPLOY REFUSED:", e); return 4
    except Exception as e: print("BENCH EXPORT FAILED:", e); return 3
    finally: lf.close()


if __name__ == "__main__":
    sys.exit(main())
