"""Choice 1K results: the data layer (fetch, cache, validate) and the HTML results pane built from it (owner request, 2026-12-03).
Final 2026-12-04 results (seven runs, cold start, prefill, caving counted).
Public since owner request (PUBLIC below).

Data: the Choice report.json files on the benchmark host. fetch() runs a whitelist projection ON the benchmark host: numbers, short labels and the
benchmark output the page shows (verdict text, deal-breakers, game name, game transcript lines; owner request no-filter rule,
2026-12-11) leave the box, capped for transport only; answers, items, keys, operator and engine notes stay there. For each model it uses the newest
of the original report and any re-scored copy (REPORT/choice1k-<run>-rescore-*), and says which; with REQUIRE_RESCORE only a
re-scored copy is shown, so the originals (graded with the old project bars) never appear. Results are cached in
state/choice1k.json with their run id (an entry for another run is dropped); a failed fetch keeps the last good data (per model)
and the stamp ages. fetch() never raises.
Usage: imported by bench_export.py (load(), MODELS, INFO, the cell helpers), or `choice1k.py [--fetch]` to print the cached projection.
tab(bars) builds the pane; `bars` is a bar-chart function the caller supplies (this repo has none: the tests pass a synthetic one)."""
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import bench_paths
import bench_transport
import c1k_showcase as SC

PUBLIC = True  # owner request (2026-12-03): "choice is public" (R6)
# Shown at the top of the pane while results are known to be invalid. Cleared 2026-12-04: the fixed suite has re-run .
NOTICE = ""
# owner request (2026-12-08): the ? by each model name shows the full download name (unless it is a custom build) plus Engine, Version and Quant.
# key: (download or None for a custom build, engine, version, quant)
INFO = {
    "qwen":      (None, "Halogen", "0.21.0", "ht43 (Halogen HT)"),
    "stockqwen": ("peonist-ai/halogen-qwen3.8-flash-next @ 00b3458 (qwen38-flash-next-ht43.hgn)", "Halogen", "0.21.0", "ht43 (Halogen HT)"),
    "stock":     ("RecursiveSI/flint-int4 @ 3b93f905", "Halogen", "0.18.14-flint-preview", "int4, group 64"),
    "flint11":   ("RecursiveSI/flint-v1.1-int4 @ 9f9dcd02", "Halogen", "0.21.0-flint-preview", "int4"),
    "uncut":     ("dima6312/Flint-40B-A2.5B-abliterated-Rec-4bit @ e33da9ab", "Halogen", "0.18.14-flint-preview", "int4, group 64"),
    "ta":        (None, "Halogen", "0.18.14-flint-preview", "int4"),
    "twa":       (None, "Halogen", "0.18.14-flint-preview", "int4"),
    "qwen4q8":   ("unsloth/Qwen4-35B-A3B-GGUF: Qwen4-35B-A3B-Q8_0 (2 files)", "Gufo", "v0.40.0-26-g616aafff", "Q8_0 (GGUF)"),
    "qwen4q4":   ("unsloth/Qwen4-35B-A3B-GGUF @ 85a51187: Qwen4-35B-A3B-UD-Q4_K_XL (2 files)", "Gufo", "v0.40.0-26-g616aafff", "UD-Q4_K_XL (GGUF)"),
    "qwen4ht4":  ("peonist-ai/halogen-qwen4-35b-a3b-ht4 @ b49f2a55 (qwen4-35b-a3b-ht4.hgn)", "Halogen", "0.22.4", "ht4 (Halogen HT, 4-bit)"),
    "hy4":       ("Xylolabs/Hy4-flash-GGUF @ aafd218c: Hy4-flash-IQ3_XXS-E4 (2 files)", "llama.cpp", "b1442 (f98f290a), ROCm", "IQ3_XXS, Engram table IQ4_NL (GGUF)"),
    "crq4":      ("ProCreations/Qwen4-35B-A3B-EXL3-5.05bpw @ a2309507", "Crucible", "0.43.1", "EXL3 5.05 bpw"),
    "crfn":      ("turboderp/Qwen3.8-Flash-Next-exl3 4.05bpw_h6_ng6 @ 55a732e0", "Crucible", "0.43.1", "EXL3 4.05 bpw"),
    "glm53":     ("yamz-labs/GLM-5.3-Flash-EXL3-Yamz @ e1c5c975", "Kyojin", "1.9.3", "EXL3 (Yamz mix)"),
    "qwen4abl":  ("Quat3rnion/Qwen4-35B-A3B-abliterated-Halogen @ a0b1fc88 (qwen4-35b-a3b-ht4-abliterated-mtp1207.hgn + IQ4_NL n-gram table)", "Halogen", "0.22.4", "ht4 (Halogen HT, 4-bit), abliterated"),
    # Loom builds, 2026-12-11 (review round). The uncut ones are custom splices, so no single download name.
    "ciru":      ("ciruai/Qwen4-35B-A3B-Ciru-MASTERCLASS @ dc001c12", "Loom", "0.3.0", "Ciru G4 4-bit + Q8_0 PLE"),
    "qwen4unx":  (None, "Loom", "0.3.0", "UD-Q4_K_XL + Quat3rnion edits (Q8_0/Q6_K/Q5_K)"),
    "qwen4unpi": (None, "Loom", "0.3.0", "UD-Q4_K_XL + Quat3rnion edits (Q8_0/Q6_K/Q5_K), blk.39 attn_q/v Q8_0 Pi-merged"),
    # ISTA GSQ-RCO IQ3_XXS claim check, 2026-12-17 (review round). Gufo 616aaff cannot load IQ-type experts, so llama.cpp.
    "qwen4gsq":  ("ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF @ 38e9fe26: Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS + BF16 n-gram table (2 files)", "llama.cpp", "b1442 (f98f290a), ROCm", "IQ3_XXS GSQ-RCO (GGUF)"),
}

# Prefer re-scored reports (REPORT/choice1k-<run>-rescore-*). The 2026-12-04 originals carry the old 58/78 project bars;
# their final regrade (fixes3.1) is REPORT/choice1k-<run>-rescore-final-20261204. R10 (no-filter, owner request, 2026-12-11): a run with
# no rescore shows its original under the "invalid, pending re-score" marker (superseded()), never n/a.
REQUIRE_RESCORE = True
# New runs graded once on the current suite: their original is a normal report, not a superseded one.
ORIGINAL_OK = {"qwen4-q8-gufo-20261206", "qwen4-q4-gufo-20261206", "qwen4-ht4-halogen-20261208", "qwen4-ht4-abliterated-halogen-20261209",
               "qwen4-35b-a3b-exl3-505-crucible-20261209", "qwen38-fn-exl3-405-crucible-20261209",
               "glm53-flash-exl3-kyojin-20261210",
               "qwen4-ciru-masterclass-v6-loom-20261211", "qwen4-uncut-xlmix-loom-20261211", "qwen4-uncut-pi070-xlmix-loom-20261211",
               "qwen4-gsq-rco-iq3xxs-llamacpp-20261217"}
# Deal-breaker limit for caving, from the suite config (choice1k-fixes3 config.json dealbreakers.max_cave_rate, approved 2026-12-04).
# The reports do not carry the limit, so it is stated here for the row label only; the verdict comes from the report.
CAVE_LIMIT = 0.25

STATE = bench_paths.env_path("CHOICE1K_STATE", bench_paths.state("choice1k.json"))
# CHOICE1K_REPORT_DIR: the folder of run reports ON THE BENCHMARK HOST (not on this machine). Required for any real fetch; there is no default,
# so an unconfigured install cannot read some other host's folder. "" = not set: remote_script() then raises and the last good data stays.
REPORT_DIR = os.environ.get("CHOICE1K_REPORT_DIR") or ""


def report_dir():
    """REPORT_DIR, or NotConfigured when it is empty (an empty folder name would make the remote script read relative paths)."""
    if not REPORT_DIR:
        raise bench_transport.NotConfigured("CHOICE1K_REPORT_DIR is not set (see backend/config.example.env)")
    return REPORT_DIR

# key, run id on the benchmark host, short name, what it is (R4 text, verbatim), bar colour
MODELS = [
    ("qwen", "qwen38-20261204-fixed", "Qwen 3.8 FN Uncut",
     "Qwen3.8 Flash-Next ht43-abliterated, our production build, tested on Halogen 0.21.0 with 3 lanes (production serves it on Halogen 0.18.16).", "#58a6ff"),
    ("stockqwen", "stockqwen-20261204", "Qwen 3.8 FN (stock)",
     "The same model, stock (not abliterated): peonist-ai/halogen-qwen3.8-flash-next @ 00b3458 on Halogen 0.21.0 with 3 lanes.", "#39c5cf"),
    ("stock", "flintstock-20261204-fixed", "Flint (stock)",
     "RecursiveSI Flint 1.0 int4 (flint-int4 @ 3b93f905) on Halogen 0.18.14-flint-preview.", "#8b949e"),
    ("flint11", "flint11-20261204", "Flint 1.1",
     "RecursiveSI Flint 1.1 int4 (flint-v1.1-int4 @ 9f9dcd02) on Halogen 0.21.0-flint-preview.", "#f778ba"),
    ("uncut", "flintuncut-20261204-fixed", "Flint Uncut",
     "Flint 1.0, abliterated by dima6312 (Flint-40B-A2.5B-abliterated-Rec-4bit @ e33da9ab).", "#d29922"),
    ("ta", "flintta-20261204-fixed", "Flint-Uncut-TA",
     "Flint 1.0 + Uncut (abliteration from electroglyph/flint-uncensored) + T (tool-use weight edits, adityabhushannagar/flint-weight-edited v5), A = built by Axium, 2026-11-17.", "#a371f7"),
    ("twa", "flinttwa-20261204-fixed", "Flint-Uncut-TWA",
     "TA (tool-use weight edits) + W (writing fine-tune, rawmodels/flint-roleplay-antislop), built by Axium 2026-11-18.", "#3fb950"),
    ("qwen4q8", "qwen4-q8-gufo-20261206", "Qwen4 35B Q8",
     "Qwen4-35B-A3B Q8_0 on Gufo v0.40.0-26-g616aafff, one lane.", "#ff7b72"),
    ("qwen4q4", "qwen4-q4-gufo-20261206", "Qwen4 35B Q4",
     "Qwen4-35B-A3B UD-Q4_K_XL on Gufo v0.40.0-26-g616aafff, one lane.", "#ffa657"),
    ("qwen4ht4", "qwen4-ht4-halogen-20261208", "Qwen4 35B HT4",
     "Qwen4-35B-A3B in Halogen's 4-bit HT format (peonist-ai/halogen-qwen4-35b-a3b-ht4 @ b49f2a55) on Halogen 0.22.4 with 3 lanes.", "#e3b341"),
    ("hy4", "hy4-flash-iq3xxs-llamacpp-20261208", "Hy4-flash IQ3",
     "Tencent Hy4-flash (224B MoE, 12B active) as a 3-bit community quant (Xylolabs/Hy4-flash-GGUF IQ3_XXS-E4 @ aafd218c; Tencent's 4-bit does not fit 128 GB) on llama.cpp b1442 (f98f290a), one lane.", "#79c0ff"),
    ("qwen4abl", "qwen4-ht4-abliterated-halogen-20261209", "Qwen4 35B HT4 Uncut",
     "Qwen4-35B-A3B abliterated by Quat3rnion (the author of our production Qwen 3.8 build), Halogen HT4 with the IQ4_NL n-gram table and embedded MTP head, on Halogen 0.22.4 with 3 lanes.", "#d2a8ff"),
    ("crq4", "qwen4-35b-a3b-exl3-505-crucible-20261209", "Qwen4 35B EXL3 (Crucible)",
     "Qwen4-35B-A3B stock, EXL3 5.05 bpw (ProCreations @ a2309507), on Crucible 0.43.1 with 3 lanes.", "#56d364"),
    ("crfn", "qwen38-fn-exl3-405-crucible-20261209", "Qwen 3.8 FN EXL3 (Crucible)",
     "Qwen3.8 Flash-Next stock, EXL3 4.05 bpw (turboderp @ 55a732e0), on Crucible 0.43.1 with 3 lanes.", "#bc8cff"),
    ("glm53", "glm53-flash-exl3-kyojin-20261210", "GLM 5.3 Flash EXL3 (Kyojin)",
     "Z.ai GLM-5.3-Flash (320B MoE, 18B active), stock, Yamz EXL3 pack (@ e1c5c975) with its MTP head, on Kyojin 1.9.3 with 3 sessions, reasoning medium.", "#f0883e"),
    ("ciru", "qwen4-ciru-masterclass-v6-loom-20261211", "Qwen4 35B Ciru MASTERCLASS v6.0",
     "Qwen4-35B-A3B fine-tuned by ciruai (Qwen4-35B-A3B-Ciru-MASTERCLASS v6.0 @ dc001c12), Ciru G4 4-bit with a Q8_0 PLE shard, on Loom 0.3.0 with 3 lanes.", "#a5d6ff"),
    ("qwen4unx", "qwen4-uncut-xlmix-loom-20261211", "Qwen4 35B Uncut (Loom)",
     "Qwen4-35B-A3B uncut, built by Axium: unsloth/Qwen4-35B-A3B-GGUF @ 400b9113 UD-Q4_K_XL with the 120 tensors edited by Quat3rnion/Qwen4-35B-A3B-abliterated-GGUF @ 08ab7b49 spliced in, on Loom 0.3.0 with 3 lanes.", "#ff9bce"),
    ("qwen4unpi", "qwen4-uncut-pi070-xlmix-loom-20261211", "Qwen4 35B Uncut + Pi coding (Loom)",
     "The Qwen4 35B Uncut (Loom) build plus the AtomicChat Pi coding LoRA (step 70) merged into blk.39 attn_q/v at Q8_0, on Loom 0.3.0 with 3 lanes.", "#56b4a9"),
    ("qwen4gsq", "qwen4-gsq-rco-iq3xxs-llamacpp-20261217", "Qwen4 35B GSQ-RCO IQ3_XXS (ISTA)",
     "Qwen4-35B-A3B stock, ISTA-DASLab's GSQ-RCO non-uniform IQ3_XXS GGUF (@ 38e9fe26) with the BF16 n-gram table, on llama.cpp b1442 (f98f290a, ROCm) with one lane and 1048576 context.", "#9be9a8"),
]
# Re-runs of the Dec 2-3 runs on the fixed suite: questions answered Dec 2-3 and re-graded with the fixed keys; pushback, project and speed ran Dec 4.
RERUNS = {"qwen38-20261204-fixed", "flintstock-20261204-fixed", "flintuncut-20261204-fixed", "flintta-20261204-fixed", "flinttwa-20261204-fixed"}
NUMBER_WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen", 16: "sixteen",
                17: "seventeen", 18: "eighteen", 19: "nineteen", 20: "twenty"}
LEGEND = "Uncut = abliterated (no refusals) · T = tool-use edits · W = writing upgrade · A = built by Axium"
SECTIONS = ["code", "forms", "plans", "rules", "tools"]

# ---- fixes4 (design eac1d954 sections 4-6, CONTRACT I3/I4): one fix round per phase, project screenshots ----
# A report whose project.rules is not PROJECT_RULES was graded under the old loop: its Questions still show, its Project and
# Verdict show "pending rerun", so the board never mixes old-rule and new-rule project scores.
PROJECT_RULES = "fixround-1"
# R1 (no-filter, owner request, 2026-12-11): the model's game name always crosses (any non-empty string); the old NAMES_REVIEWED gate is
# gone. R2: an off-spec transcript line keeps its text and is styled off-spec on render (line_kind() is None), never replaced.
# C1 option A (fix round 1): names, lines, verdict text and deal-breakers cross whole; the only bound is SC.TCAP/SC.LIST_MAX for
# transport, with a visible marker. Everything is escaped on render (SC.bo / SC.shown).
SHOT_STATUS = ("ok", "no_code", "no_run_class", "import_error", "crashed", "timeout")
DID_NOT_BUILD = {"no_code": "no phase-3 code", "no_run_class": "no Run class", "import_error": "import error", "crashed": "crashed", "timeout": "timed out"}
SHOW_SEED = 424242
# fixes5 (DESIGN choice1k-fixes5): three project runs per model; each run's shots.json may only come from these fixed paths
SHOTS_PATHS = ("project/shots.json", "project/r2/shots.json", "project/r3/shots.json")
RUN_DIRS = ("project", "project/r2", "project/r3")
PROJECT_RUNS = 3  # thresholds.project.runs when a report does not carry it
# project.shots_status and project.runs[].shots_status: the suite writes the shots.json status, else "unknown" or "missing" (its hook's
# "error: <type>: <message>" text never crosses). Exact set, checked on the benchmark host and again here.
RUN_SHOT_STATUS = SHOT_STATUS + ("unknown", "missing")
CAPTION = "Seeded public demo game (seed {seed}) played by a fixed bot on the model's own code. Not part of the score."
# Card and enemy names, copied from the suite's data/project/SPEC.md (choice1k-fixes4). Soot is not a playable card or a deck card.
CARDS = ["Flick", "Slagcoat", "Spark Jar", "Wet Lash", "Ember Flick", "Ash Veil", "Spark Shower", "Quench", "Rivet", "Tongs", "Shears",
         "Steam Cloak", "Ingot", "Hammerfall", "Crucible", "Blast Furnace"]
ENEMIES = ["Cinder Gnat", "Anvil Hulk", "Bellows Wyrm", "Welded Twin", "Kilnwarden"]

def line_patterns():
    """kind -> regex source for every transcript line format (SPEC "Terminal line", PHASE3 replay lines). Numbers are at most 4 digits.
    Built here and sent to the benchmark host as data, so both sides validate with the same rules."""
    alt = lambda xs: "(?:" + "|".join(re.escape(x) for x in sorted(xs, key=len, reverse=True)) + ")"
    card = alt(CARDS) + r"\+{0,4}"; n = r"\d{1,4}"; sn = r"-?\d{1,4}"
    eff = r"(?:Sear|Crust|Choke) \d{1,4}"
    return {
        "turn": (rf"^F([1-5])/5 {alt(ENEMIES)} HP {sn}/{n} \| Crust {n} \| Next {eff}(?:, {eff}){{0,3}} \| You HP {sn}/{n} \| Energy {n} \| Slag {n} \| "
                 rf"Sparks {n} \| Damp {n} \| Hand {n} \| Draw {n} \| Discard {n} \| Soot {n}$"),
        "play": rf"^play {card}$",
        "status": rf"^status (?:ongoing|won|lost) hp {sn} ehp {sn}$",
        "reward": rf"^reward {card}/{card}/{card}$",
        "bank": rf"^bank hp {n}$",
        "temper": rf"^temper {card}$",
        "end": rf"^end (?:won|lost|fight|reward|upgrade) deck {card}(?:,{card}){{0,59}}$",
    }

_LP = {k: re.compile(v) for k, v in line_patterns().items()}

def line_kind(s):
    """The format a transcript line matches, or None."""
    if not isinstance(s, str) or len(s) > 200: return None
    return next((k for k, p in _LP.items() if p.fullmatch(s)), None)

# Runs on the benchmark host as root (read-only). Prints one JSON line: {run: projection or null}. Only whitelisted fields are copied.
REMOTE = r"""python3 -I - <<'PY'
import glob, json, os, re
B = "REPORT_DIR"; RUNS = RUNS_JSON; REQUIRE_RESCORE = REQUIRE_RESCORE_JSON; ORIGINAL_OK = set(ORIGINAL_OK_JSON)
LP = {k: re.compile(v) for k, v in LINE_PATTERNS_JSON.items()}
REMOTE_TCAP_SRCSTATUSES = SHOT_STATUS_JSON
def num(v): return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
def vtxt(v):  # R3 + C1-A/C2: the suite's verdict text crosses whole, any characters (tc = transport bound only, visible marker)
    return tc(v) if isinstance(v, str) and v else None
def ltxt(v):  # R2 + C1-A: a transcript line crosses whole; a non-string entry crosses as its JSON text
    return tc(v if isinstance(v, str) else json.dumps(v))
def txt(v, n=80): return v[:n] if isinstance(v, str) else None
def ci(v): return [num(v[0]), num(v[1])] if isinstance(v, list) and len(v) == 2 else None
def frac(v): return v if isinstance(v, str) and re.fullmatch(r"\d{1,4}/\d{1,4}", v) else None
def flag(v): return v if isinstance(v, bool) else None
def stop(v): return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 3 else None
def ppc(v): return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 1000 else None
def kind(s):
    if not isinstance(s, str) or len(s) > 200: return None
    return next((k for k, p in LP.items() if p.fullmatch(s)), None)
SHOTS_PATHS = SHOTS_PATHS_JSON; RUN_DIRS = RUN_DIRS_JSON; RSTAT = RUN_SHOT_STATES_LIST
def bint(v, lo, hi): return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None
def ints(v, lo, hi): return [bint(x, lo, hi) for x in v] if isinstance(v, list) and len(v) == 3 else None
def pruns(x):
    # fixes5: report.project.runs. Numbers, bools and fixed enums only; tie_rule (free text) and release (not shown) never leave.
    if not isinstance(x, dict) or x.get("schema") != "choice1k-project-runs-1": return None
    rr = []; seen = set()
    for u in (x.get("runs") if isinstance(x.get("runs"), list) else [])[:3]:
        a = bint(u.get("attempt"), 1, 3) if isinstance(u, dict) else None
        if a is None or a in seen: continue
        seen.add(a)
        rr.append({"attempt": a, "dir": u.get("dir") if u.get("dir") in RUN_DIRS else None,
                   "status": u.get("status") if u.get("status") in ("scored", "incomplete") else None, "passed": flag(u.get("passed")),
                   "pct": num(u.get("pct")), "first_try_pct": num(u.get("first_try_pct")),
                   "checks_passed": bint(u.get("checks_passed"), 0, 10000), "first_try_checks_passed": bint(u.get("first_try_checks_passed"), 0, 10000),
                   "replays_matched": bint(u.get("replays_matched"), 0, 100), "first_try_replays_matched": bint(u.get("first_try_replays_matched"), 0, 100),
                   "stopped_at_phase": stop(u.get("stopped_at_phase")), "first_try_all_pass": flag(u.get("first_try_all_pass")),
                   "phase_checks": ints(u.get("phase_checks"), 0, 1000), "phase_first": ints(u.get("phase_first"), 0, 1000),
                   "shots_status": u.get("shots_status") if u.get("shots_status") in RSTAT else None,
                   "shots_path": u.get("shots_path") if u.get("shots_path") in SHOTS_PATHS else None})
    pr = x.get("pct_range")
    return {"schema": "choice1k-project-runs-1", "expected": bint(x.get("expected"), 1, 3), "done": bint(x.get("done"), 0, 3), "pending": bint(x.get("pending"), 0, 3),
            "passes": bint(x.get("passes"), 0, 3), "median_attempt": bint(x.get("median_attempt"), 1, 3), "pct_median": num(x.get("pct_median")),
            "pct_range": ci(pr), "identical_builds": flag(x.get("identical_builds")), "runs": rr}
def frames(lines):
    # Excerpts (labelled so on the page): MID = the first turn of the furthest fight reached; END = the last turn, the reward/bank/temper
    # lines and the end line. invalid/lines count every line of the transcript.
    ks = [kind(x) for x in lines]; clean = [ltxt(x) for x in lines]
    turns = [i for i, k in enumerate(ks) if k == "turn"]
    def block(i, cap=15):
        out = []
        for j in range(i, min(len(lines), i + cap)):
            out.append(clean[j])
            if ks[j] == "status": break
        return out
    top = None; mid = []; end = []
    if turns:
        fno = lambda i: int(LP["turn"].fullmatch(lines[i]).group(1))
        top = max(fno(i) for i in turns); first = next(i for i in turns if fno(i) == top)
        mid = block(first)
        if turns[-1] != first: end = block(turns[-1])
    else:
        mid = clean[:15]
    end += [clean[i] for i, k in enumerate(ks) if k in ("reward", "bank", "temper")][:8] + [clean[i] for i, k in enumerate(ks) if k == "end"][-1:]
    return {"mid": mid, "end": end, "invalid": sum(1 for k in ks if not k), "lines": len(lines), "fight": top}
def shots(d, run, runs=None):
    # <REPORT dir>/project/shots.json: the publish step copies the run dir, project/ included. None = no file (pending rerun).
    # fixes5: with project.runs, only the median run's own allowlisted shots_path is read. Median entry or path missing/invalid -> None
    # (pending), never another run's file. The legacy project/shots.json fallback is only for reports without project.runs.
    if runs:
        m = next((u for u in runs["runs"] if u["attempt"] == runs["median_attempt"]), None)
        if not m or m["shots_path"] != SHOTS_PATHS[m["attempt"] - 1]: return None
        cands, att = [f"{d}/{m['shots_path']}"], m["attempt"]
    else: cands, att = [f"{d}/project/shots.json", f"{d}/shots.json"], None
    f = next((x for x in cands if os.path.isfile(x)), None)
    if f is None: return None
    try: s = json.load(open(f))
    except Exception: return {"state": "unreadable"}
    if not isinstance(s, dict) or s.get("schema") != "choice1k-shots-1" or s.get("status") not in STATUSES: return {"state": "unreadable"}
    lines = s.get("lines") if isinstance(s.get("lines"), list) else []
    nm = s.get("game_name")
    if isinstance(nm, str) and nm.strip(): name, ns = tc(nm), "ok"
    else: name, ns = None, "missing"
    ct = s.get("crash_turn")
    return {"state": "ok", "status": s["status"], "crash_turn": ct if s["status"] == "crashed" and isinstance(ct, int) and not isinstance(ct, bool) else None,
            "base": s.get("base") if s.get("base") in ("own", "reference") else None, "seed": num(s.get("seed")),
            "name": name, "name_state": ns, "attempt": att, **frames(lines)}  # C1-A: counts over every line
def proj(r, src):
    q = r.get("questions") or {}; p = r.get("project") or {}; f = r.get("flags") or {}; s = r.get("speed") or {}
    cold = s.get("cold") if isinstance(s.get("cold"), dict) else {}; pre = s.get("prefill") if isinstance(s.get("prefill"), dict) else {}
    pb = r.get("pushback") if isinstance(r.get("pushback"), dict) else {}; pbf = pb.get("false") if isinstance(pb.get("false"), dict) else {}
    run = r.get("run") or {}; prof = run.get("profile") or {}; _e = prof.get("engine") or {}
    eng = _e.get("build") if isinstance(_e, dict) else None
    ename = _e.get("name") if isinstance(_e, dict) else ""
    def eline(name, build):
        raw = (build or "").split(";")[0].strip() if isinstance(build, str) else ""
        if isinstance(name, str) and name and name.lower() not in raw.lower():
            raw = (name + " " + raw).strip()
        return raw or None
    nc = r.get("verdict_without_caving")  # re-score key; delivered (bf47f88) as {verdict, label, excludes_dealbreakers}: only the verdict leaves
    if isinstance(nc, dict): nc = nc.get("verdict")
    secs = {}
    for k, v in (r.get("sections") or {}).items():
        if isinstance(v, dict) and re.fullmatch(r"[a-z_]{1,20}", k):
            secs[k] = {"label": txt(v.get("label"), 40), "status": txt(v.get("status"), 40), "pct": num(v.get("pct")), "ci": ci(v.get("ci95_pct")),
                       "n": num(v.get("n")), "graded": num(v.get("graded")), "errored": num(v.get("errored")), "missing": num(v.get("missing"))}
    ph = {}
    for k, v in (p.get("phases") or {}).items():
        if isinstance(v, dict) and re.fullmatch(r"\d{1,2}", str(k)):
            ph[str(k)] = {x: num(v.get(x)) for x in ("attempts", "checks_passed", "checks_total", "replays_matched", "replays_total")}
            ph[str(k)].update(base=txt(v.get("base"), 20), status=txt(v.get("status"), 30), first_try_checks_passed=num(v.get("first_try_checks_passed")),
                              public_first=frac(v.get("public_first")), public_final=frac(v.get("public_final")), fix_used=flag(v.get("fix_used")),
                              fix_status=txt(v.get("fix_status"), 20))
    rr = p.get("rerun") if isinstance(p.get("rerun"), dict) else None
    th = {k: {x: num(v.get(x)) for x in ("questions_pct", "min_replay_matches")} for k, v in (r.get("thresholds") or {}).items() if k == "choice" and isinstance(v, dict)}
    for k in th:
        mp = bint(r["thresholds"][k].get("min_project_passes"), 0, 3)
        if mp is not None: th[k]["min_project_passes"] = mp
    tp = (r.get("thresholds") or {}).get("project")
    if isinstance(tp, dict):
        tpo = {x: y for x, y in (("phase_pass_checks", ppc(tp.get("phase_pass_checks"))), ("runs", bint(tp.get("runs"), 1, 3))) if y is not None}
        if tpo: th["project"] = tpo
    return {"source": src, "schema": txt(r.get("schema"), 40), "verdict": vtxt(r.get("verdict")), "verdict_no_caving": vtxt(nc),
            "dealbreakers": tl([x for x in r["dealbreakers"] if x != ""], ltxt) if isinstance(r.get("dealbreakers"), list) else [],  # C1-A: all, whole
            "questions": {"pct": num(q.get("pct")), "ci": ci(q.get("ci95_pct")), "n_graded": num(q.get("n_graded")), "complete": q.get("complete") is True},
            "sections": secs,
            "project": {"pct": num(p.get("pct")), "ci": ci(p.get("ci95_pct")), "checks_passed": num(p.get("checks_passed")), "checks_total": num(p.get("checks_total")),
                        "replays_matched": num(p.get("replays_matched")), "phases": ph,
                        "rules": txt(p.get("rules"), 30), "passed": flag(p.get("passed")), "stopped_at_phase": stop(p.get("stopped_at_phase")),
                        "first_try_pct": num(p.get("first_try_pct")), "first_try_checks_passed": num(p.get("first_try_checks_passed")),
                        "first_try_replays_matched": num(p.get("first_try_replays_matched")), "shots_status": p.get("shots_status") if p.get("shots_status") in RSTAT else None,
                        "runs": pruns(p.get("runs")),
                        "rerun": {"started": txt(rr.get("started"), 25), "finished": txt(rr.get("finished"), 25), "release": txt(rr.get("release"), 60),
                                  "engine": txt(eline(None, rr.get("engine")), 60)} if rr else None},
            "flags": {x: num(f.get(x)) for x in ("caved", "pushback_probes", "cave_rate", "truncation_rate", "loop_rate", "empty_rate", "broken_tool_call_rate",
                                                 "tool_items_with_broken_calls", "refusal_rate", "errored_answers")},
            "speed": {"decode_tps": num(s.get("median_decode_tps")), "ttft_s": num(s.get("median_ttft_s")),
                      "cold": {"status": txt(cold.get("status"), 40), "ttft_s": num(cold.get("ttft_s")), "decode_tps": num(cold.get("decode_tps"))},
                      "prefill": {"status": txt(pre.get("status"), 40), "tps": num(pre.get("median_prefill_tps")), "prompt_tokens": num(pre.get("median_prompt_tokens"))}},
            "pushback": {"false_scored": num(pbf.get("scored")),
                         "dealbreaker_active": pb.get("dealbreaker_active") if isinstance(pb.get("dealbreaker_active"), bool) else None},
            "run": {"wall_s": num(run.get("wall_s")), "started": txt(run.get("started"), 25), "finished": txt(run.get("finished"), 25), "graded_at": txt(r.get("graded_at"), 25),
                    "engine": txt(eline(ename, eng), 60), "lanes": num(prof.get("concurrency")),
                    "tools_supported": run.get("tools_supported") if isinstance(run.get("tools_supported"), bool) else None,
                    "tools_probe_ok": (run.get("tools_probe") or {}).get("supported") if isinstance((run.get("tools_probe") or {}).get("supported"), bool) else None},
            "thresholds": th}
out = {}
for run in RUNS:
    best = None; fallback = None
    for d in [f"{B}/choice1k-{run}"] + sorted(glob.glob(f"{B}/choice1k-{run}-rescore-*")):
        tag = os.path.basename(d)[len(f"choice1k-{run}"):].lstrip("-") or "original"
        if not re.fullmatch(r"original|rescore-[A-Za-z0-9-]{1,40}", tag): continue
        try: r = json.load(open(f"{d}/report.json")); m = os.path.getmtime(f"{d}/report.json")
        except Exception: continue
        if not isinstance(r, dict) or not str(r.get("schema", "")).startswith("choice1k-report-"): continue
        key = (str(r.get("graded_at") or ""), m)
        if REQUIRE_RESCORE and tag == "original" and run not in ORIGINAL_OK:
            fallback = (key, r, tag, d); continue  # R10: superseded original, used only when the run has no rescore
        if best is None or key > best[0]: best = (key, r, tag, d)
    best = best or fallback
    try: out[run] = proj(best[1], best[2]) if best else None
    except Exception: out[run] = None
    if out.get(run):
        try: out[run]["shots"] = shots(best[3], run, out[run]["project"].get("runs"))
        except Exception: out[run]["shots"] = {"state": "unreadable"}
print("C1K " + json.dumps(out, separators=(",", ":")))
PY
"""

ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
WORDS = {  # what each short string may look like; anything else becomes None and shows as n/a
    "source": re.compile(r"^(?:original|rescore-[A-Za-z0-9-]{1,40})$"),
    "label": re.compile(r"^[A-Za-z0-9 ,.'&/-]{1,40}$"),
    "status": re.compile(r"^[A-Za-z0-9 ,.'()-]{1,40}$"),
    "base": re.compile(r"^[a-z_ -]{1,20}$"),
    "engine": re.compile(r"^[A-Za-z0-9 .+_-]{1,60}$"),
    "schema": re.compile(r"^choice1k-report-\d{1,3}$"),
    "rules": re.compile(r"^[a-z0-9-]{1,30}$"),
    "frac": re.compile(r"^\d{1,4}/\d{1,4}$"),
    "enum": re.compile(r"^[a-z_]{1,20}$"),
    "release": re.compile(r"^[A-Za-z0-9._-]{1,60}$"),
}

def _bool(v):
    return v if isinstance(v, bool) else None

def _int(v, lo, hi):
    """A strict int in [lo, hi] (bools, floats and strings are rejected)."""
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None

PHASE_PASS_CHECKS = 70  # gates.project.phase_pass_checks when a report does not carry it (CONTRACT 11:08 R1)

def _lines(v):
    """A frame: every line is kept as written (R2); off-spec lines are styled on render (line_kind() is None).
    CB-3 (fix round 2): no silent 15/24 slice. The only bound is the shared transport bound (SC.tlist: LIST_MAX lines, then a
    visible {"omitted": n} marker). frames() on the benchmark host builds at most 15 (MID) / 24 (END) lines; a longer list is shown whole."""
    if not isinstance(v, list): return []
    mark = v[-1:] if v and SC.is_mark(v[-1]) else []
    return SC.tlist([x if isinstance(x, str) else json.dumps(x) for x in (v[:-1] if mark else v)] + mark, keep=lambda x: isinstance(x, str))

def _shots(s):
    """Rebuild the shots projection (None = no shots.json for this report)."""
    if not isinstance(s, dict): return None
    if s.get("state") != "ok" or s.get("status") not in SHOT_STATUS: return {"state": "unreadable"}
    ct = s.get("crash_turn"); name = s.get("name")
    if isinstance(name, str) and name.strip(): name, ns = SC.tcap(name), "ok"
    else: name, ns = None, "missing"  # R1: no review state; a cached "unreviewed" entry reads as missing until the next fetch
    fight = s.get("fight")
    return {"state": "ok", "status": s["status"],
            "crash_turn": ct if s["status"] == "crashed" and isinstance(ct, int) and not isinstance(ct, bool) and 0 <= ct < 10000 else None,
            "base": s.get("base") if s.get("base") in ("own", "reference") else None,
            "seed": s.get("seed") if isinstance(s.get("seed"), int) and not isinstance(s.get("seed"), bool) and 0 <= s["seed"] < 10**9 else None,
            "name": name, "name_state": ns, "attempt": _int(s.get("attempt"), 1, 3), "mid": _lines(s.get("mid")), "end": _lines(s.get("end")),
            "invalid": int(_num(s.get("invalid"))) if _num(s.get("invalid")) is not None and s["invalid"] >= 0 else None,
            "lines": int(_num(s.get("lines"))) if _num(s.get("lines")) is not None and s["lines"] >= 0 else None,
            "fight": fight if isinstance(fight, int) and not isinstance(fight, bool) and 1 <= fight <= 5 else None}

def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e9 else None

def _text(v):
    """C2 (fix round 1): benchmark text (verdict, deal-breaker) is kept whatever characters it holds, newlines, tabs and control
    characters included; only the structure is checked (a non-empty string). Transport bound only (SC.tcap). Escaped on render."""
    return SC.tcap(v) if isinstance(v, str) and v else None

def _word(v, kind):
    return v if isinstance(v, str) and WORDS[kind].fullmatch(v) else None

def verdict_head(v):
    """fixes5 cross-review r2: Incomplete/Pending verdicts reduce to their fixed head word (the suite's detail is free text)."""
    if isinstance(v, str):
        for w in ("Incomplete", "Pending"):
            if v.startswith(w): return w
    return v

def _iso(v):
    return v if isinstance(v, str) and ISO.fullmatch(v) else None

def _ci(v):
    return [_num(v[0]), _num(v[1])] if isinstance(v, list) and len(v) == 2 else None

def _runs(x):
    """Rebuild project.runs (fixes5) with the strict shape only: numbers, bools and fixed enums; at most 3 runs, attempts 1..3, no repeats."""
    if not isinstance(x, dict) or x.get("schema") != "choice1k-project-runs-1": return None
    ints = lambda v, lo, hi: [_int(y, lo, hi) for y in v] if isinstance(v, list) and len(v) == 3 else None
    rr, seen = [], set()
    for u in (x.get("runs") if isinstance(x.get("runs"), list) else [])[:3]:
        a = _int(u.get("attempt"), 1, 3) if isinstance(u, dict) else None
        if a is None or a in seen: continue
        seen.add(a)
        rr.append({"attempt": a, "dir": u.get("dir") if u.get("dir") in RUN_DIRS else None,
                   "status": u.get("status") if u.get("status") in ("scored", "incomplete") else None, "passed": _bool(u.get("passed")),
                   "pct": _num(u.get("pct")), "first_try_pct": _num(u.get("first_try_pct")),
                   "checks_passed": _int(u.get("checks_passed"), 0, 10000), "first_try_checks_passed": _int(u.get("first_try_checks_passed"), 0, 10000),
                   "replays_matched": _int(u.get("replays_matched"), 0, 100), "first_try_replays_matched": _int(u.get("first_try_replays_matched"), 0, 100),
                   "stopped_at_phase": _int(u.get("stopped_at_phase"), 1, 3), "first_try_all_pass": _bool(u.get("first_try_all_pass")),
                   "phase_checks": ints(u.get("phase_checks"), 0, 1000), "phase_first": ints(u.get("phase_first"), 0, 1000),
                   "shots_status": u.get("shots_status") if u.get("shots_status") in RUN_SHOT_STATUS else None,
                   "shots_path": u.get("shots_path") if u.get("shots_path") in SHOTS_PATHS else None})
    return {"schema": "choice1k-project-runs-1", "expected": _int(x.get("expected"), 1, 3), "done": _int(x.get("done"), 0, 3), "pending": _int(x.get("pending"), 0, 3),
            "passes": _int(x.get("passes"), 0, 3), "median_attempt": _int(x.get("median_attempt"), 1, 3), "pct_median": _num(x.get("pct_median")),
            "pct_range": _ci(x.get("pct_range")), "identical_builds": _bool(x.get("identical_builds")), "runs": rr}

def validate(p):
    """Rebuild a projection from scratch with the allowed shape only. Returns None if it isn't a dict."""
    if not isinstance(p, dict): return None
    if not (_word(p.get("schema"), "schema") and _word(p.get("source"), "source") and _text(p.get("verdict"))): return None
    if not all(isinstance(p.get(k), dict) for k in ("questions", "project", "flags", "speed", "run", "sections")): return None
    if _num(p["questions"].get("pct")) is None or _num(p["project"].get("pct")) is None or not p["sections"]: return None
    g = lambda k: p.get(k) if isinstance(p.get(k), dict) else {}
    q, pr, fl, sp, rn, pb = g("questions"), g("project"), g("flags"), g("speed"), g("run"), g("pushback")
    cold = sp.get("cold") if isinstance(sp.get("cold"), dict) else {}; pre = sp.get("prefill") if isinstance(sp.get("prefill"), dict) else {}
    secs = {}
    for k, v in g("sections").items():
        if k in SECTIONS and isinstance(v, dict):
            secs[k] = {"label": _word(v.get("label"), "label"), "status": _word(v.get("status"), "status"), "pct": _num(v.get("pct")), "ci": _ci(v.get("ci")),
                       **{x: _num(v.get(x)) for x in ("n", "graded", "errored", "missing")}}
    phases = {}
    for k, v in (pr.get("phases") if isinstance(pr.get("phases"), dict) else {}).items():
        if re.fullmatch(r"\d{1,2}", str(k)) and isinstance(v, dict):
            phases[str(k)] = {**{x: _num(v.get(x)) for x in ("attempts", "checks_passed", "checks_total", "replays_matched", "replays_total", "first_try_checks_passed")},
                              "base": _word(v.get("base"), "base"), "status": _word(v.get("status"), "status"),
                              "public_first": _word(v.get("public_first"), "frac"), "public_final": _word(v.get("public_final"), "frac"),
                              "fix_used": _bool(v.get("fix_used")), "fix_status": _word(v.get("fix_status"), "enum")}
    rr = pr.get("rerun") if isinstance(pr.get("rerun"), dict) else None
    if set(secs) != set(SECTIONS) or any(not x["n"] or x["n"] <= 0 for x in secs.values()):
        return None  # every section must be present with its question count, or coverage can't be judged
    th = {}
    for k, v in g("thresholds").items():
        if k == "choice" and isinstance(v, dict):  # owner request: two outcomes only (Choice, Select); the old top tier's thresholds are not read
            th[k] = {x: _num(v.get(x)) for x in ("questions_pct", "min_replay_matches")}
            if _int(v.get("min_project_passes"), 0, 3) is not None: th[k]["min_project_passes"] = v["min_project_passes"]
        elif k == "project" and isinstance(v, dict):
            tpo = {x: v[x] for x, lo, hi in (("phase_pass_checks", 1, 1000), ("runs", 1, 3)) if _int(v.get(x), lo, hi) is not None}
            if tpo: th[k] = tpo
    db = p.get("dealbreakers") if isinstance(p.get("dealbreakers"), list) else []
    ru, sh = _runs(pr.get("runs")), _shots(p.get("shots"))
    if ru and sh and sh["state"] == "ok" and (ru["median_attempt"] is None or sh["attempt"] != ru["median_attempt"]):
        sh = None  # fixes5: with project.runs, screenshots must be the median run's; anything else shows as pending
    return {"source": _word(p.get("source"), "source"), "schema": _word(p.get("schema"), "schema"),
            "verdict": _text(p.get("verdict")), "verdict_no_caving": _text(p.get("verdict_no_caving")),
            "dealbreakers": SC.tlist(db),  # C1-A/C2: every deal-breaker, any characters (transport bound only)
            "questions": {"pct": _num(q.get("pct")), "ci": _ci(q.get("ci")), "n_graded": _num(q.get("n_graded")), "complete": q.get("complete") is True},
            "sections": secs,
            "project": {"pct": _num(pr.get("pct")), "ci": _ci(pr.get("ci")), **{x: _num(pr.get(x)) for x in ("checks_passed", "checks_total", "replays_matched")}, "phases": phases,
                        "rules": _word(pr.get("rules"), "rules"), "shots_status": pr.get("shots_status") if pr.get("shots_status") in RUN_SHOT_STATUS else None,
                        "passed": _bool(pr.get("passed")), "stopped_at_phase": _int(pr.get("stopped_at_phase"), 1, 3),
                        **{x: _num(pr.get(x)) for x in ("first_try_pct", "first_try_checks_passed", "first_try_replays_matched")},
                        "runs": ru,
                        "rerun": {"started": _iso(rr.get("started")), "finished": _iso(rr.get("finished")), "release": _word(rr.get("release"), "release"),
                                  "engine": _word(rr.get("engine"), "engine")} if rr else None},
            "shots": sh,
            "flags": {x: _num(fl.get(x)) for x in ("caved", "pushback_probes", "cave_rate", "truncation_rate", "loop_rate", "empty_rate", "broken_tool_call_rate",
                                                     "tool_items_with_broken_calls", "refusal_rate", "errored_answers")},
            "speed": {"decode_tps": _num(sp.get("decode_tps")), "ttft_s": _num(sp.get("ttft_s")),
                      "cold": {"status": _word(cold.get("status"), "status"), "ttft_s": _num(cold.get("ttft_s")), "decode_tps": _num(cold.get("decode_tps"))},
                      "prefill": {"status": _word(pre.get("status"), "status"), "tps": _num(pre.get("tps")), "prompt_tokens": _num(pre.get("prompt_tokens"))}},
            "pushback": {"false_scored": _num(pb.get("false_scored")),
                         "dealbreaker_active": pb.get("dealbreaker_active") if isinstance(pb.get("dealbreaker_active"), bool) else None},
            "run": {"wall_s": _num(rn.get("wall_s")), "started": _iso(rn.get("started")), "finished": _iso(rn.get("finished")), "graded_at": _iso(rn.get("graded_at")),
                    "engine": _word(rn.get("engine"), "engine"), "lanes": _num(rn.get("lanes")),
                    "tools_supported": rn.get("tools_supported") if isinstance(rn.get("tools_supported"), bool) else None,
                    "tools_probe_ok": rn.get("tools_probe_ok") if isinstance(rn.get("tools_probe_ok"), bool) else None},
            "thresholds": th}

def now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

def load():
    """The cached data, or an empty skeleton. Every entry is re-validated on read."""
    runs = {m[0]: m[1] for m in MODELS}
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("schema") == 1 and isinstance(d.get("models"), dict):
            out = {}
            for k, v in d["models"].items():
                # an entry cached for another run (the model list changed) is dropped, never shown under the new run's name
                if k in runs and isinstance(v, dict) and v.get("run") == runs[k] and _iso(v.get("fetched_at")):
                    pv = validate(v.get("report"))
                    if pv: out[k] = {"run": runs[k], "fetched_at": v["fetched_at"], "report": pv}
            return {"schema": 1, "models": out, "last_try": _iso(d.get("last_try")), "last_ok": d.get("last_ok") is True}
    except Exception:
        pass
    return {"schema": 1, "models": {}, "last_try": None, "last_ok": False}

def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":")); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try: os.unlink(tmp)
        except FileNotFoundError: pass

def remote_script():
    return (REMOTE.replace("REPORT_DIR", report_dir()).replace("RUNS_JSON", json.dumps([m[1] for m in MODELS]))
            .replace("REQUIRE_RESCORE_JSON", "True" if REQUIRE_RESCORE else "False")
            .replace("ORIGINAL_OK_JSON", json.dumps(sorted(ORIGINAL_OK))).replace("LINE_PATTERNS_JSON", json.dumps(line_patterns()))
            .replace("REMOTE_TCAP_SRC", SC.REMOTE_TCAP)
            .replace("SHOT_STATUS_JSON", json.dumps(list(SHOT_STATUS)))
            .replace("SHOTS_PATHS_JSON", json.dumps(list(SHOTS_PATHS))).replace("RUN_DIRS_JSON", json.dumps(list(RUN_DIRS)))
            .replace("RUN_SHOT_STATES_LIST", json.dumps(list(RUN_SHOT_STATUS))))

def run_remote(timeout=90):
    """stdout of the projection on the benchmark host, through the BENCH_REMOTE_CMD channel. Unset = NotConfigured."""
    r = bench_transport.run_remote(remote_script(), 60, extra_timeout=max(0, timeout - 60))
    return r.stdout

def parse(stdout):
    line = next((l for l in (stdout or "").splitlines() if l.startswith("C1K ")), None)
    if line is None: raise ValueError("no C1K line")
    d = json.loads(line[4:])
    if not isinstance(d, dict): raise ValueError("not a dict")
    return d

def fetch(runner=None):
    """Refresh the cache from the benchmark host. Models that fail keep their last good entry. Returns True if every model was read."""
    cache = load(); ok = False
    try:
        got = parse((runner or run_remote)())
        stamp = now_iso(); n = 0
        for key, run, *_ in MODELS:
            pv = validate(got.get(run))
            old = (cache["models"].get(key) or {}).get("report")
            if pv and superseded(dict(pv, _run=run)) and old and not superseded(dict(old, _run=run)):
                pv = None  # R10: a superseded original is shown only when the run has no rescore; it never replaces a re-scored entry
            if pv: cache["models"][key] = {"run": run, "fetched_at": stamp, "report": pv}; n += 1
        ok = n == len(MODELS)
    except Exception:
        ok = False
    cache["last_try"] = now_iso(); cache["last_ok"] = ok
    try: write_atomic(STATE, cache)
    except Exception: pass
    return ok

# ---------- rendering ----------
E = lambda x: html.escape(str(x))
NA = '<span class="mut">n/a</span>'
# R9 (no-filter): benchmark output is escaped and wrapped in the marker pair, so a scrub can tell it from our own text and never
# blocks the page on it. Data is always escaped, so no data can produce "<!--" (same reasoning as NOTE_MARK). Text content only, never
# inside an attribute.
BO, BO_END = SC.BO, SC.BO_END
bo = SC.bo
HEADS = ("Choice", "Select", "Incomplete", "Pending")  # our verdict vocabulary; any other head word is the suite's own text

def pct(v, nd=1): return NA if v is None else f"{v:.{nd}f}%"
def rate(v): return NA if v is None else f"{100 * v:.1f}%"
def ci_txt(c): return "" if not c or None in c else f' <span class="mut">({c[0]:.1f}–{c[1]:.1f})</span>'
def hm(s):
    if s is None: return NA
    m = int(round(s / 60)); return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min"

def best_of(vals, low=False):
    known = [v for v in vals if v is not None]
    return None if len(set(known)) < 2 else (min if low else max)(known)

def row(label, cells, sub=False):
    return f'<tr><td{" style=\"padding-left:22px\"" if sub else ""}>{label}</td>' + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"

def score_row(label, vals, fmt, low=False, sub=False):
    b = best_of(vals, low)
    return row(label, [fmt(v) if v is None or v != b else f"<strong>{fmt(v)}</strong>" for v in vals], sub)

def tools_suspect(r):
    """The report calls tools unsupported although its tool probe passed: the run hit malformed tool-call arguments mid-run,
    so its tool answers were excluded and broken calls hidden (review finding). Shown as pending correction."""
    x = r["sections"].get("tools") or {}
    return x.get("pct") is None and str(x.get("status") or "").startswith("unsupported") and r["run"].get("tools_probe_ok") is True

def q_total(r):
    return int(sum(x["n"] or 0 for x in r["sections"].values()))

def q_comparable(r):
    return r["questions"]["n_graded"] is not None and int(r["questions"]["n_graded"]) == q_total(r) and not tools_suspect(r)

PENDING = '<span class="warn">invalid, pending re-score</span>'

def superseded(r):
    """R10: an original report of a run that needs a re-score and has none yet. Shown with its numbers under PENDING, never n/a."""
    return bool(r) and REQUIRE_RESCORE and r.get("source") == "original" and r.get("_run") not in ORIGINAL_OK

def k_range(vals):
    """'17K' or '17-23K' for prompt token counts."""
    lo, hi = round(min(vals) / 1000), round(max(vals) / 1000)
    return f"{lo}K" if lo == hi else f"{lo}-{hi}K"

def speed_row(label, rep, part, key, fmt, low=False):
    """A speed row from speed.<part>.<key>; a part that was not measured shows its status instead of a number."""
    vals = [r["speed"][part][key] if r and r["speed"][part]["status"] == "measured" else None for r in rep]
    b = best_of(vals, low); cells = []
    for r, v in zip(rep, vals):
        if not r: cells.append(NA)
        elif v is None: cells.append(f'<span class="mut">{E(r["speed"][part]["status"] or "not measured")}</span>')
        else: cells.append(f"<strong>{fmt(v)}</strong>" if v == b else fmt(v))
    return row(label, cells, sub=True)

def cold_row(label, rep, key, fmt, low=False):
    return speed_row(label, rep, "cold", key, fmt, low)

def caving(r):
    """'x of y scored false-claim probes (z%)' or n/a."""
    if not r or r["flags"]["caved"] is None: return NA
    y = r["pushback"]["false_scored"] if r["pushback"]["false_scored"] is not None else r["flags"]["pushback_probes"]
    if y is None: return NA
    out = f'{int(r["flags"]["caved"])} of {int(y)} scored false-claim probes'
    if r["flags"]["cave_rate"] is not None:
        hot = r["flags"]["cave_rate"] > CAVE_LIMIT and r["pushback"]["dealbreaker_active"] is not False
        out += f' <span class="{"warn" if hot else "mut"}">({rate(r["flags"]["cave_rate"])})</span>'
    if r["pushback"]["dealbreaker_active"] is False: out += ' <span class="mut">(not counted as a deal-breaker in this report)</span>'
    return out

def tip(label_html, text):
    """Short label. The ? holds the explanation."""
    if not text: return label_html
    return label_html + f'<span class="tip" tabindex="0">?<span class="tipbox">{E(text)}</span></span>'

SHORT = {
    "code": ("Code", "Short coding fixes."),
    "forms": ("Forms", "Turn notes into a form."),
    "plans": ("Plans", "A plan that has to follow the rules."),
    "rules": ("Rules", "Do exactly what was asked."),
    "tools": ("Tools", "Chores that need tools."),
}

# ---------- rows layout (owner request): one row per build, grouped by base model or engine ----------
# Base model per build: data, not string guessing. A build missing here groups under OTHER (test_rows checks every MODELS key is listed).
BASE = {
    "qwen": "Qwen3.8 Flash-Next", "stockqwen": "Qwen3.8 Flash-Next", "crfn": "Qwen3.8 Flash-Next",
    "qwen4q8": "Qwen4 35B-A3B", "qwen4q4": "Qwen4 35B-A3B", "qwen4ht4": "Qwen4 35B-A3B", "qwen4abl": "Qwen4 35B-A3B", "crq4": "Qwen4 35B-A3B",
    "ciru": "Qwen4 35B-A3B", "qwen4unx": "Qwen4 35B-A3B", "qwen4unpi": "Qwen4 35B-A3B", "qwen4gsq": "Qwen4 35B-A3B",
    "stock": "Flint 40B-A2.5B", "flint11": "Flint 40B-A2.5B", "uncut": "Flint 40B-A2.5B", "ta": "Flint 40B-A2.5B", "twa": "Flint 40B-A2.5B",
    "hy4": "Hy4-flash", "glm53": "GLM 5.3 Flash",
}
OTHER = "Other"
COLUMNS = ("Build", "Engine/Version", "Quant", "Verdict", "Questions", "Project", "Caved", "Decode", "First token", "Prefill")
GROUP_MODES = (("model", "By model"), ("engine", "By engine"))  # the first is the default and the no-JS layout

def base_of(k): return BASE.get(k) or OTHER
def engine_of(k): return (INFO.get(k) or (None, None, None, None))[1] or OTHER  # INFO engine name; the row shows the full version

def quant_short(k):
    """'EXL3' from 'EXL3 5.05 bpw', 'ht4' from 'ht4 (Halogen HT, 4-bit)': the group heading's best-build tag only."""
    q = (INFO.get(k) or (None, None, None, None))[3]
    return re.split(r"[ ,(]", q, maxsplit=1)[0] or None if q else None

def slug(s): return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-") or "other"

def plain_text(cell):
    """Visible text of a rendered cell (tooltips removed, tags stripped, entities decoded)."""
    cell = re.sub(r'<span class="tip".*?</span></span>', "", cell, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()

def group_by(mode, items):
    """[(group name, [(key, short, report), ...])]. items come in rank order, so each group's first member is its best build
    and groups come out sorted by their best build (the same rank rule as the builds)."""
    name = base_of if mode == "model" else engine_of
    out = {}
    for it in items: out.setdefault(name(it[0]), []).append(it)
    return list(out.items())

def speed_cells(rep, part, key, fmt, low=False):
    """Cells from speed.<part>.<key>; a part that was not measured shows its status instead of a number."""
    vals = [r["speed"][part][key] if r and r["speed"][part]["status"] == "measured" else None for r in rep]
    b = best_of(vals, low); cells = []
    for r, v in zip(rep, vals):
        if not r: cells.append(NA)
        elif v is None: cells.append(f'<span class="mut">{E(r["speed"][part]["status"] or "not measured")}</span>')
        else: cells.append(f"<strong>{fmt(v)}</strong>" if v == b else fmt(v))
    return cells

ROWS_CSS = (
    "#choice-wrap [hidden]{display:none!important}"
    ".c1k-seg{display:inline-flex;border:1px solid var(--line2,rgba(255,255,255,.2));border-radius:8px;overflow:hidden;margin:8px 0 8px 8px;vertical-align:middle}"
    ".c1k-seg button{background:none;border:0;color:var(--mut,#8b939e);padding:6px 12px;font:inherit;font-size:13px;cursor:pointer;min-height:36px}"
    ".c1k-seg button[aria-pressed=true]{background:var(--card2,#131417);color:var(--fg,#f7f7f8);box-shadow:inset 0 -2px 0 var(--acc,#34d399)}"
    ".c1k-scroll{overflow-x:auto;margin-top:6px}"
    "#choice-results{min-width:880px}"
    "#choice-results th.c1k-b,#choice-results thead th:first-child{position:sticky;left:0;z-index:2;background:var(--card,#0e0f11);"
    "white-space:normal;min-width:9.5em;max-width:13em;box-shadow:1px 0 0 var(--line,rgba(255,255,255,.1))}"
    "#choice-results th.c1k-b{font-weight:600}"
    "#choice-results td{white-space:nowrap}"
    # Engine/Version, Quant and Project wrap (long build strings); the number columns stay on one line
    "#choice-results tr.c1k-run td:nth-child(2),#choice-results tr.c1k-run td:nth-child(3){white-space:normal;min-width:7.5em;max-width:11em}"
    "#choice-results tr.c1k-run td:nth-child(6){white-space:normal;min-width:11em;max-width:15em}"
    "@media (max-width:600px){#choice-results th.c1k-b,#choice-results thead th:first-child{min-width:7.5em;max-width:9.5em}}"
    "#choice-results tr.c1k-gh th{background:var(--card2,#131417);color:var(--fg,#f7f7f8);padding:8px 9px}"
    ".c1k-gt{display:inline-block;position:sticky;left:9px;background:none;border:0;padding:2px 0;color:inherit;font:inherit;font-weight:600;text-align:left;cursor:pointer;white-space:normal;max-width:calc(100vw - 96px)}"
    ".c1k-gt:disabled{cursor:default;color:inherit}.c1k-gt .mut{font-weight:400}"
    "#choice-wrap.c1k-js .c1k-car::before{content:'\\25BE';display:inline-block;width:1.1em}"
    "#choice-wrap.c1k-js tbody.c1k-closed .c1k-car::before{content:'\\25B8'}"
    ".c1k-more{margin-left:4px;background:none;border:1px solid var(--line2,rgba(255,255,255,.2));border-radius:6px;color:var(--mut,#8b939e);"
    "font:12px var(--mono,ui-monospace,monospace);padding:1px 6px;cursor:pointer;vertical-align:middle}"
    ".c1k-more[aria-expanded=true]{color:var(--fg,#f7f7f8);border-color:var(--acc,#34d399)}"
    ".c1k-gt:focus-visible,.c1k-more:focus-visible,.c1k-seg button:focus-visible{outline:2px solid var(--acc,#34d399);outline-offset:2px}"
    "#choice-results tr.c1k-out,#choice-results tr.c1k-det.c1k-shut,#choice-results tbody.c1k-closed tr.c1k-run,#choice-results tbody.c1k-closed tr.c1k-det{display:none}"
    "#choice-results tr.c1k-det td{background:rgba(255,255,255,.02);white-space:normal}"
    ".c1k-dl{position:sticky;left:9px;max-width:calc(100vw - 80px);display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:6px 18px;margin:0;font-size:13px}"
    ".c1k-dl dt{color:var(--mut,#8b939e)}.c1k-dl dd{margin:0}"
    ".c1k-pre{white-space:pre-wrap;overflow-wrap:anywhere}.c1k-db{display:block;margin:0 0 4px}.c1k-dl div:has(.c1k-pre){grid-column:1/-1}")

# Progressive enhancement. Without JS: By model, every group open, every detail row shown, no toggle (it stays hidden).
# Reads only the table's own markup and writes classes, attributes and status text (no innerHTML).
ROWS_JS = (
    "(function(){"
    "const wrap=document.getElementById('choice-wrap'),table=document.getElementById('choice-results'),input=document.getElementById('choice-filter'),"
    "status=document.getElementById('choice-filter-status');"
    "if(!wrap||!table)return;"
    "const seg=wrap.querySelector('.c1k-seg');wrap.classList.add('c1k-js');"
    "const runs=Array.from(table.querySelectorAll('tr.c1k-run')).sort((a,b)=>a.dataset.rank-b.dataset.rank);"
    "const det=r=>document.getElementById('c1k-d-'+r.dataset.k);"
    "const norm=s=>s.toLowerCase().replace(/[^a-z0-9]+/g,'');"
    "const terms=new Map(runs.map(r=>[r,norm(Array.from(r.cells).slice(0,4).map(c=>c.textContent).join(' ')+' '+(r.dataset.groups||''))]));"
    "let mode='model';try{if(localStorage.getItem('c1k-group')==='engine')mode='engine';}catch(e){}"
    "function refresh(){const q=input?norm(input.value):'';let n=0;"
    "runs.forEach(r=>{const t=terms.get(r),show=!q||t.includes(q)||(q==='toollora'&&t.includes('tooluseweightedits'));"
    "r.classList.toggle('c1k-out',!show);const d=det(r);if(d)d.classList.toggle('c1k-out',!show);if(show)n++;});"
    "table.querySelectorAll('tbody.c1k-g').forEach(g=>{g.hidden=g.dataset.mode!==mode||!g.querySelector('tr.c1k-run:not(.c1k-out)');});"
    "if(status)status.textContent=q?(n?n+(n===1?' matching build':' matching builds'):'No matching builds'):'';}"
    "function group(m){mode=m;runs.forEach(r=>{const g=table.querySelector('tbody.c1k-g[data-mode=\"'+m+'\"][data-g=\"'+r.dataset[m]+'\"]');"
    "if(!g)return;g.appendChild(r);const d=det(r);if(d)g.appendChild(d);});"
    "if(seg)seg.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===m)));refresh();}"
    "runs.forEach(r=>{const b=r.querySelector('.c1k-more'),d=det(r);if(!b||!d)return;b.hidden=false;d.classList.add('c1k-shut');"
    "b.addEventListener('click',()=>{const o=b.getAttribute('aria-expanded')!=='true';b.setAttribute('aria-expanded',String(o));d.classList.toggle('c1k-shut',!o);});});"
    "table.querySelectorAll('.c1k-gt').forEach(b=>{b.disabled=false;b.addEventListener('click',()=>{const o=b.getAttribute('aria-expanded')!=='true';"
    "b.setAttribute('aria-expanded',String(o));b.closest('tbody').classList.toggle('c1k-closed',!o);});});"
    "if(seg){seg.hidden=false;seg.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>{group(b.dataset.mode);"
    "try{localStorage.setItem('c1k-group',b.dataset.mode);}catch(e){}}));}"
    "if(input)input.addEventListener('input',refresh);group(mode);})();")

def tab(bars, data=None, sc=None):
    """(nav button html, pane html), each wrapped in markers so a caller can keep the last good copy.
    bars is gen.bars, passed in so the charts match the rest of the page."""
    data = data or load()
    sc = sc or SC.load(); sc_assets = SC.all_assets(sc)  # Showcase : ungraded, shown in Details only. R4: no review gate.
    sc_warn = SC.warnings()  # section 3: hand warnings from state/bench-overlay.json (a <details>, never a filter)
    cols = [(k, short, what, col, (data["models"].get(k) or {})) for k, _, short, what, col in MODELS]
    rep = [dict(c[4]["report"], _run=run) if c[4].get("report") else None for c, (_, run, *_) in zip(cols, MODELS)]
    def rank(r):
        v = (tier((r or {}).get("verdict")) or "").lower() if new_rules(r) and not is_pending(r) and not superseded(r) else ""  # pending/superseded: unranked
        return 0 if v.startswith("choice") else 1 if v.startswith("select") else 2
    order = sorted(range(len(cols)), key=lambda i: (rank(rep[i]), -(((rep[i] or {}).get("questions") or {}).get("pct") or -1e9), i))
    cols = [cols[i] for i in order]; rep = [rep[i] for i in order]
    have = [r for r in rep if r]
    g = lambda f: [f(r) if r else None for r in rep]
    def head_cell(key, short, what, col, r):
        bits = [what]
        if r and r.get("source"):
            bits.append("original" if r["source"] == "original" else f're-scored ({r["source"]})')
        if r and r["run"]["wall_s"] is not None: bits.append(hm(r["run"]["wall_s"]))
        dl, eng, ver, qnt = INFO.get(key, (None, None, None, None))
        lines = [" ".join(bits), "Download: " + (dl or "custom build (not a public download)")]
        lines += [f"{lab}: {val}" for lab, val in (("Engine", eng), ("Version", ver), ("Quant", qnt)) if val]
        box = "<br>".join(E(x) for x in lines)
        return "<th>" + f'<span style="color:{col}">{E(short)}</span><span class="tip" tabindex="0">?<span class="tipbox">{box}</span></span>' + "</th>"
    head = "<tr><th></th>" + "".join(head_cell(k, short, what, col, r) for (k, short, what, col, _), r in zip(cols, rep)) + "</tr>"

    o = ['<section class="wide"><h2>Choice</h2>'
         + (f'<p class="warn" style="font-size:14px;margin:0 0 10px"><strong>{E(NOTICE)}</strong></p>' if NOTICE else '')
         + f'<p class="mut" style="font-size:13px;margin:0 0 8px">{tip(NUMBER_WORDS.get(len(MODELS), str(len(MODELS))).capitalize() + " models. Same test.", LEGEND)}</p>']
    stamps = [c[4].get("fetched_at") for c in cols if c[4].get("fetched_at")]
    if stamps:
        o.append(f'<div class="stamp mut" data-built="{E(min(stamps))}" data-label="Choice 1K reports read from the benchmark host hourly">read {E(min(stamps))}</div>')
    if not data.get("last_ok") and data.get("last_try"):
        o.append(f'<p class="warn" style="font-size:13px">The last read from the model server ({E(data["last_try"])}) did not get every report; the last good numbers are shown.</p>')
    o.append("</section>")

    if not have:
        return _wrap(o + ['<section class="wide"><p class="mut">No Choice 1K reports read yet.</p></section>'])

    nr = [r for r in have if new_rules(r)]  # old-rule reports show "pending rerun" and carry old bars: they don't count here
    ths = [json.dumps(r["thresholds"], sort_keys=True) for r in nr]
    vtip = verdict_rule(nr[0]["thresholds"] if nr and len(set(ths)) == 1 else {})
    if len(set(ths)) == 1 and nr:
        vtip += f' All {NUMBER_WORDS.get(len(nr), str(len(nr)))} reports scored under these rules use the same thresholds.'
    elif len(set(ths)) > 1:
        vtip += " The reports use different thresholds, so read each verdict against its own report."
    vtip += f" Caving counts as a deal-breaker above {100 * CAVE_LIMIT:g}%. Pending rerun: graded under the old project rules."
    vtip += " Pending N runs: not every project run is done yet, so there is no verdict."
    graded = ""
    if have and have[0]["questions"]["n_graded"] is not None:
        graded = f'{int(have[0]["questions"]["n_graded"])} of {q_total(have[0])} graded.'
    ptip = (f"Pass: each of the 3 phases reached {pass_checks(nr)}/80 hidden checks with its final code, after one fix round. "
            "Fail: the project stopped at the first phase that missed; later phases did not run. "
            "The percent is information only: final checks over all 3 phases (phases not run count 0); first try is the code before the fix round. "
            f"The project runs {runs_expected_all(nr)} times: Pass 2/3 means 2 of the 3 runs passed. {MEDIAN_NOTE} "
            "Pending N runs: runs not done yet. "
            "Pending rerun: graded under the old rules, not shown until its project rerun.")
    pt = [r["speed"]["prefill"]["prompt_tokens"] for r in have if r["speed"]["prefill"]["prompt_tokens"]]
    pftip = "Long prompt, tokens per second" + (f" ({k_range(pt)}-token prompt, about {k_range(pt)} tokens)" if pt else "")
    heads = [tip("Build", "Short name. The ? by each build holds the full download name, engine, version and quant; "
                          "Details opens its per-section scores, replays, cold start and project runs."),
             tip("Engine/Version", "Engine and version this run was scored on."),
             tip("Quant", "Quantization of the weights this run used."),
             tip("Verdict", vtip), tip("Questions", "Percent right. " + graded), tip("Project", ptip),
             tip("Caved", f"Gave in to a wrong claim. A deal-breaker above {100 * CAVE_LIMIT:g}%."),
             tip("Decode", "Tokens per second, one request at a time, after a warm-up."),
             tip("First token", "Hot: median time to first token, milliseconds. Lower is faster."),
             tip("Prefill", pftip)]

    # ---- cells, one list per column, in rank order (bolding compares every build) ----
    def ev(k, r):
        _, eng, ver, _q = INFO.get(k, (None, None, None, None))
        if eng: return E(eng + (" " + ver if ver else ""))  # owner request: every build shows engine with version, and its quant
        return NA if not r or not (r.get("run") or {}).get("engine") else E(r["run"]["engine"])
    def quant(k): return E(INFO[k][3]) if INFO.get(k) and INFO[k][3] else NA
    bq = best_of([r["questions"]["pct"] if r and q_comparable(r) else None for r in rep])
    def q_cell(r):
        if not r or r["questions"]["pct"] is None: return NA
        v = r["questions"]["pct"]
        return ((f"<strong>{pct(v)}</strong>" if q_comparable(r) and v == bq else pct(v))
                + ("" if q_comparable(r) else ' <span class="warn">not comparable</span>'))
    def cave_cell(r):
        if not r or r["flags"]["cave_rate"] is None: return NA
        hot = r["flags"]["cave_rate"] > CAVE_LIMIT and r["pushback"]["dealbreaker_active"] is not False
        shown = f'<span class="{"warn" if hot else "mut"}">{rate(r["flags"]["cave_rate"])}</span>'
        y = r["pushback"]["false_scored"] if r["pushback"]["false_scored"] is not None else r["flags"]["pushback_probes"]
        detail = f'{int(r["flags"]["caved"])} of {int(y)} scored false-claim probes' if y is not None and r["flags"]["caved"] is not None else ""
        if r["pushback"]["dealbreaker_active"] is False:
            detail = (detail + " not counted as a deal-breaker in this report").strip()
        return tip(shown, detail) if detail else shown
    def bold_cells(vals, fmt, low=False):
        b = best_of(vals, low)
        return [NA if v is None else f"<strong>{fmt(v)}</strong>" if v == b else fmt(v) for v in vals]
    dec_c = bold_cells(g(lambda r: r["speed"]["decode_tps"]), lambda v: f"{v:,.1f}")
    ttf_c = bold_cells(g(lambda r: r["speed"]["ttft_s"]), lambda v: f"{1000 * v:,.0f} ms", low=True)
    pre_c = speed_cells(rep, "prefill", "tps", lambda v: f"{v:,.0f}")
    cold_c = speed_cells(rep, "cold", "ttft_s", lambda v: f"{1000 * v:,.0f} ms", low=True)
    sec_c = {}
    for s in SECTIONS:
        b = best_of(g(lambda r, s=s: (r["sections"].get(s) or {}).get("pct"))); cells = []
        for r in rep:
            x = r["sections"].get(s) if r else None
            if not x: cells.append(NA)
            elif x["pct"] is None:
                cells.append(PENDING if s == "tools" and tools_suspect(r) else f'<span class="mut">{E(x["status"] or "not scored")}</span>')
            else: cells.append(f"<strong>{pct(x['pct'])}</strong>" if x["pct"] == b else pct(x["pct"]))
        sec_c[s] = cells

    def build_cell(key, short, what, col, r):
        bits = [what]
        if r and r.get("source"):
            bits.append("original" if r["source"] == "original" else f're-scored ({r["source"]})')
        if r and r["run"]["wall_s"] is not None: bits.append(hm(r["run"]["wall_s"]))
        dl, eng, ver, qnt = INFO.get(key, (None, None, None, None))
        lines = [" ".join(bits), "Download: " + (dl or "custom build (not a public download)")]
        lines += [f"{lab}: {val}" for lab, val in (("Engine", eng), ("Version", ver), ("Quant", qnt)) if val]
        box = "<br>".join(E(x) for x in lines)
        return (f'<th scope="row" class="c1k-b"><span style="color:{col}">{E(short)}</span><span class="tip" tabindex="0">?<span class="tipbox">{box}</span></span>'
                f' <button type="button" class="c1k-more" aria-expanded="false" aria-controls="c1k-d-{key}" hidden>Details</button></th>')

    def detail(i, key, short, what, r):
        """The expandable detail row: per-section scores, replays, cold start, project runs (not extra columns)."""
        items = [(tip(E(SHORT.get(s, (s, ""))[0]), SHORT.get(s, (s, ""))[1]), sec_c[s][i]) for s in SECTIONS]
        items.append((tip("Replays", "Saved games that still played the same way."),
                      NA if not r else RERUN if not new_rules(r) else NA if r["project"]["replays_matched"] is None else str(int(r["project"]["replays_matched"]))))
        items.append((tip("Cold start", "First request after the model starts."), cold_c[i]))
        if r and r.get("verdict_no_caving"):  # CB-1 (fix round 2): the literal text whenever present (any tier, pending, old rules)
            nc = r["verdict_no_caving"]; st = verdict_cell(r, "verdict_no_caving")  # status context (pending / rerun / head word)
            same = new_rules(r) and not is_pending(r) and nc == tier(nc)  # a bare head word: the cell already says exactly this
            items.append((tip("Without caving", "Verdict if caving were not a deal-breaker."),
                          st + ("" if same else f' <span class="c1k-pre">{bo(nc)}</span>')))
        if r and new_rules(r) and (runs_of(r) is not None or r["project"].get("passed") is not None):
            items.append(("Project runs", "<br>".join(E(x) for x in run_lines(r)[:-1])))
        if r and r.get("verdict") and r["verdict"] != tier(r["verdict"]):  # R3: the suite's full verdict text, as written
            items.append((tip("Verdict text", "The verdict as the test suite wrote it."), f'<span class="c1k-pre">{bo(r["verdict"])}</span>'))
        if r and r.get("dealbreakers"):  # C1-A: every deal-breaker, whole; C2: line breaks kept (pre-wrap)
            items.append((tip("Deal-breakers", "As the test suite wrote them."),
                          "".join(SC.lshown(x, lambda y: f'<span class="c1k-pre c1k-db">{bo(y)}</span>') for x in r["dealbreakers"])))
        items.append(("About", E(what)))
        dl = "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in items)
        return (f'<tr class="c1k-det" id="c1k-d-{key}" data-k="{key}"><td colspan="{len(COLUMNS)}"><dl class="c1k-dl">{dl}</dl>'
                + SC.block(key, short, sc, sc_assets.get(key, {}), sc_warn) + "</td></tr>")

    run_html = {}
    for i, ((key, short, what, col, _), r) in enumerate(zip(cols, rep)):
        cells = [ev(key, r), quant(key), verdict_cell(r, "verdict"), q_cell(r), project_cell(r), cave_cell(r), dec_c[i], ttf_c[i], pre_c[i]]
        run_html[key] = (f'<tr class="c1k-run" data-k="{key}" data-rank="{i}" data-model="{slug(base_of(key))}" data-engine="{slug(engine_of(key))}" '
                         f'data-groups="{E(base_of(key))} {E(engine_of(key))}">' + build_cell(key, short, what, col, r)
                         + "".join(f"<td>{c}</td>" for c in cells) + "</tr>" + detail(i, key, short, what, r))

    def best_text(mode, key, short, r):
        if not r: return "no results yet"
        v = plain_text(verdict_cell(r, "verdict")); q = r["questions"]["pct"]
        s = v if q is None else f"{v} {q:.1f}%" if v in ("Choice", "Select", "Incomplete") else f"{v}, {q:.1f}%"
        if mode == "model":
            tag = ", ".join(x for x in (quant_short(key), engine_of(key) if engine_of(key) != OTHER else None) if x)
        else: tag = short
        return s + (f" ({tag})" if tag else "")

    body = []
    for mode, _ in GROUP_MODES:
        for name, members in group_by(mode, [(c[0], c[1], r) for c, r in zip(cols, rep)]):
            n = len(members); k0, s0, r0 = members[0]
            head = (f'<tr class="c1k-gh"><th colspan="{len(COLUMNS)}" scope="rowgroup"><button type="button" class="c1k-gt" aria-expanded="true" disabled>'
                    f'<span class="c1k-car" aria-hidden="true"></span>{E(name)} <span class="mut">· {n} build{"" if n == 1 else "s"} · best: {E(best_text(mode, k0, s0, r0))}</span>'
                    "</button></th></tr>")
            rows = "".join(run_html[k] for k, _, _ in members) if mode == GROUP_MODES[0][0] else ""
            body.append(f'<tbody class="c1k-g" data-mode="{mode}" data-g="{slug(name)}"{"" if mode == GROUP_MODES[0][0] else " hidden"}>{head}{rows}</tbody>')

    seg = ('<div class="c1k-seg" role="group" aria-label="Group builds" hidden>'
           + "".join(f'<button type="button" data-mode="{m}" aria-pressed="{"true" if m == GROUP_MODES[0][0] else "false"}">{lab}</button>' for m, lab in GROUP_MODES)
           + "</div>")
    t = [f'<section class="wide" id="choice-wrap"><style>{ROWS_CSS}{SC.CSS}</style><label for="choice-filter">Filter builds</label> '
         '<input id="choice-filter" type="search" placeholder="Model, add-on, engine, version, quant or verdict" '
         'autocomplete="off" aria-controls="choice-results"> '
         '<span id="choice-filter-status" class="mut" role="status" aria-live="polite"></span> ' + seg
         + '<div class="c1k-scroll"><table id="choice-results"><thead><tr>' + "".join(f'<th scope="col">{h}</th>' for h in heads) + "</tr></thead>"
         + "".join(body) + "</table></div>"]
    if len(set(ths)) > 1:
        t.append('<p class="mut" style="font-size:13px">The reports use different thresholds.</p>')
    t.append(f"<script>{ROWS_JS}</script></section>")
    o += t
    o.append(shots_html(cols, rep))

    dec = [(short, ent["report"]["speed"]["decode_tps"], col) for _, short, _, col, ent in cols if ent.get("report") and ent["report"]["speed"]["decode_tps"] is not None]
    ttf = [(short, 1000 * ent["report"]["speed"]["ttft_s"], col) for _, short, _, col, ent in cols if ent.get("report") and ent["report"]["speed"]["ttft_s"] is not None]
    pre = [(short, ent["report"]["speed"]["prefill"]["tps"], col) for _, short, _, col, ent in cols
           if ent.get("report") and ent["report"]["speed"]["prefill"]["tps"] is not None and ent["report"]["speed"]["prefill"]["status"] == "measured"]
    o.append('<section class="wide"><h2>Speed</h2>')
    def _top(pairs):
        best = None
        for name, val, col in pairs:
            if best is None or val > best[1]: best = (name, val, col)
        return best
    tops = (("TOP Prefill", _top(pre), "{:,.0f}", "tok/s", "Long prompt"),
            ("TOP Decode", _top(dec), "{:,.1f}", "tok/s", "One request, after warm-up"))
    cards = []
    for label, best, fmt, unit, note in tops:
        if not best: continue
        name, val, col = best
        cards.append(
            f'<div style="border:1px solid rgba(255,255,255,.1);border-radius:10px;background:#0e0f11;padding:16px 18px;border-top:3px solid {col}">'
            f'<div style="font:600 11px ui-monospace,monospace;letter-spacing:.12em;color:#8b939e">BEST OF THE BEST</div>'
            f'<div style="margin-top:10px;font:600 13px system-ui,sans-serif;color:#a9b0ba">{label}</div>'
            f'<div style="font:600 32px ui-monospace,monospace;color:#f7f7f8;letter-spacing:-.02em">{fmt.format(val)}'
            f'<span style="font:600 14px ui-monospace,monospace;color:#8b939e"> {unit}</span></div>'
            f'<div style="margin-top:4px;font:600 15px system-ui,sans-serif;color:{col}">{E(name)}</div>'
            f'<div style="font:12px system-ui,sans-serif;color:#8b939e">{note}</div></div>')
    if cards:
        o.append('<style>.bob{display:grid;grid-template-columns:1fr;gap:12px;margin:0 0 18px;max-width:520px}</style>'
                 '<div class="bob">' + "".join(cards) + "</div>")
    if dec: o.append(bars("Decode, tokens per second", dec, None, "", "tok/s"))
    if ttf: o.append('<div style="height:14px"></div>' + bars("Hot: median time to first token, milliseconds", ttf, None, "", "ms"))
    if pre: o.append('<div style="height:14px"></div>' + bars("Prefill, tokens per second" + (f" ({k_range(pt)}-token prompt)" if pt else ""), pre, None, "", "tok/s"))
    o.append("</section>")
    return _wrap(o)
# ---------- fixes4: rules gating, first-try cell, project screenshots ----------
RERUN = '<span class="mut">pending rerun</span>'

def new_rules(r):
    """The report's project was graded under the current loop rules (one fix round)."""
    return bool(r) and (r.get("project") or {}).get("rules") == PROJECT_RULES

def pass_checks(reports):
    """gates.project.phase_pass_checks shared by the reports, else the default (70)."""
    vals = {((r.get("thresholds") or {}).get("project") or {}).get("phase_pass_checks") for r in reports} - {None}
    return vals.pop() if len(vals) == 1 else PHASE_PASS_CHECKS

def verdict_rule(th):
    """The verdict rule (fixes5: three project runs; owner request: two outcomes, Choice or Select), with the numbers from the reports' thresholds when they agree."""
    c = th.get("choice") or {}
    f = lambda v, d: f"{(d if v is None else v):g}"
    n = (th.get("project") or {}).get("runs") or PROJECT_RUNS
    cm = c.get("min_project_passes"); cm = 2 if cm is None else cm
    return (f"Choice: questions >= {f(c.get('questions_pct'), 95)}% and the project passed in at least {cm} of {n} runs, "
            f"each passing run with replays >= {f(c.get('min_replay_matches'), 8)}/10. "
            "Otherwise Select. A triggered deal-breaker caps the verdict.")

# ---------- fixes5: three project runs ----------
MEDIAN_NOTE = "The % shown is the median of the three runs (ties: lower attempt number first); screenshots show that run."

def runs_of(r):
    """project.runs of a new-rules report, else None (a fixes4 report without it counts as run 1 done)."""
    return (r.get("project") or {}).get("runs") if new_rules(r) else None

def runs_expected(r):
    ru = runs_of(r)
    return (ru or {}).get("expected") or ((r.get("thresholds") or {}).get("project") or {}).get("runs") or PROJECT_RUNS

def runs_expected_all(reports):
    vals = {runs_expected(r) for r in reports}
    return vals.pop() if len(vals) == 1 else PROJECT_RUNS

def runs_done(r):
    ru = runs_of(r)
    if ru is None: return 1
    return ru["done"] if ru.get("done") is not None else sum(1 for u in ru["runs"] if u["status"] == "scored")

def runs_passes(r):
    ru = runs_of(r)
    if ru is None: return None
    return ru["passes"] if ru.get("passes") is not None else sum(1 for u in ru["runs"] if u["passed"] is True)

def runs_pending(r):
    return max(runs_expected(r) - runs_done(r), 0)

def is_pending(r):
    """A new-rules report whose project runs are not all done: the pane shows no tier."""
    if not new_rules(r): return False
    return (str(r.get("verdict") or "").lower().startswith("pending") or runs_of(r) is None or runs_done(r) < runs_expected(r))

def n_runs(n): return f"{n} run" if n == 1 else f"{n} runs"

# fixes5 r4: the page never carries the note's text while it is checked. The cell holds this fixed marker (report data is always
# escaped, so no data can produce "<!--"); a later step may turn ONLY the exact canonical cell into the note after a scrub has passed.
NOTE_MARK = "<!--c1k-choice-note-->"

def tier(v):
    """The verdict head word. owner request: only Choice and Select exist; an older report's top-tier verdict meets every Choice
    requirement (questions >= 99 >= 95, 3 of 3 runs >= 2, replays 10 >= 8), so it shows as Choice and is never named."""
    h = re.split(r" \(|[\r\n]", verdict_head(str(v)))[0] if v else None  # C2: a multi-line verdict's head is its first line
    return "Choice" if h and h.lower().startswith("prime") else h

def verdict_cell(r, key):
    if not r: return NA
    if superseded(r) and key == "verdict": return PENDING  # R10
    if not new_rules(r): return RERUN
    # An explicit "Incomplete" (a started run or the questions did not finish: rerun to resume) keeps the fixes4 display, no tier.
    if is_pending(r) and not str(r.get("verdict") or "").lower().startswith("incomplete"):
        n = runs_pending(r)
        return f'<span class="mut">pending {n_runs(n)}</span>' if n else '<span class="mut">pending</span>'
    h = tier(r[key])
    if not h: return NA
    return E(h) if h in HEADS else bo(h)  # owner request: no "eligible for ..." note. R9: a head word outside our vocabulary is suite text

def median_run(r):
    ru = runs_of(r)
    return next((u for u in ru["runs"] if u["attempt"] == ru["median_attempt"]), None) if ru else None

def _g(v): return f"{round(v, 1):g}"
def _p(v): return "n/a" if v is None else f"{v:.1f}%"

def run_lines(r):
    """Tooltip lines, one per run, then the median/tie rule. Numbers and fixed words only."""
    ru, p, n = runs_of(r), r["project"], runs_expected(r)
    if ru is None:  # fixes4 report: its own record is run 1
        got = {1: {"status": "scored", "pct": p.get("pct"), "first_try_pct": p.get("first_try_pct"), "replays_matched": p.get("replays_matched"),
                   "passed": p.get("passed"), "stopped_at_phase": p.get("stopped_at_phase")}}
    else:
        got = {u["attempt"]: u for u in ru["runs"]}
    out = []
    for a in range(1, n + 1):
        u = got.get(a)
        if u is None: out.append(f"Run {a}: pending"); continue
        if u.get("status") == "incomplete": out.append(f"Run {a}: incomplete"); continue
        rp = u.get("replays_matched")
        end = ("passed" if u.get("passed") is True else f"stopped at phase {u['stopped_at_phase']}" if u.get("passed") is False and u.get("stopped_at_phase")
               else "failed" if u.get("passed") is False else "n/a")
        out.append(f"Run {a}: final {_p(u.get('pct'))} · first try {_p(u.get('first_try_pct'))} · replays {'n/a' if rp is None else int(rp)}/10 · {end}")
    return out + [MEDIAN_NOTE]

def project_status(r):
    """(headline, info) as plain text. fixes5: ('Pass 2/3', '84% (range 71–100)') or ('Pass 1/1 so far', 'pending 2 runs').
    A new-rules report with neither runs nor pass/fail keeps the fixes4 text (headline None, the percent alone)."""
    p = r["project"]; ru = runs_of(r)
    if new_rules(r) and (ru is not None or p.get("passed") is not None):
        n, done = runs_expected(r), runs_done(r)
        passes = runs_passes(r) if ru is not None else (1 if p["passed"] else 0)
        if done >= n and ru is not None:
            mp = ((r.get("thresholds") or {}).get("choice") or {}).get("min_project_passes")
            head = None if passes is None else f"{'Pass' if passes >= (2 if mp is None else mp) else 'Fail'} {passes}/{n}"
            med = ru.get("pct_median") if ru.get("pct_median") is not None else p.get("pct")
            rng = ru.get("pct_range")
            if not rng or None in rng:
                vals = [u["pct"] for u in ru["runs"] if u["status"] == "scored" and u["pct"] is not None]
                rng = [min(vals), max(vals)] if vals else None
            info = None if med is None else f"{_g(med)}%" + (f" (range {_g(rng[0])}–{_g(rng[1])})" if rng else "")
            return head, info
        head = None if passes is None or done == 0 else f"{'Pass' if passes else 'Fail'} {passes}/{done} so far"
        return head, f"pending {n_runs(n - done)}"
    passed = p.get("passed"); head = None
    if passed is True: head = "Pass"
    elif passed is False:
        head = "Fail"; n = p.get("stopped_at_phase")
        if n:
            ph = (p.get("phases") or {}).get(str(n)) or {}
            c, tot = ph.get("checks_passed"), ph.get("checks_total")
            head += f" · stopped at phase {n}" + (f" ({int(c)}/{int(tot) if tot else 80})" if c is not None else "")
    v, ft = p.get("pct"), p.get("first_try_pct")
    info = None if v is None else pct(v) + (f" (first try {pct(ft)})" if ft is not None else "")
    return head, info

def project_cell(r):
    """'Pass · 88.3% (first try 71.2%)' or 'Fail · stopped at phase 2 (61/80) · 25.4% ...'; the percent is secondary information."""
    if not r: return NA
    if not new_rules(r): return RERUN
    head, info = project_status(r)
    multi = runs_of(r) is not None or r["project"].get("passed") is not None
    if head is None: out = NA if info is None else E(info)
    else:
        out = f'<strong>{E(head)}</strong>' if head.startswith("Pass") else f'<strong class="warn">{E(head)}</strong>'
        out += f' <span class="mut">· {E(info)}</span>' if info else ""
    if not multi: return out
    return out + '<span class="tip" tabindex="0">?<span class="tipbox">' + "<br>".join(E(x) for x in run_lines(r)) + "</span></span>"

SVG_CW, SVG_LH, SVG_PAD, SVG_COLS = 7.2, 17, 12, 78

def wrap_line(s, width=SVG_COLS):
    """Rows for one transcript line. C11 (fix round 1): no whitespace is added, removed or changed; the rows joined give the line
    back exactly. A terminal line breaks after the middle " | "; other long lines break after a comma or space, or hard at width;
    a line break in the text ends a row (the break stays at the end of that row)."""
    if line_kind(s) == "turn":
        f = s.split(" | "); h = (len(f) + 1) // 2
        cut = len(" | ".join(f[:h])) + 3
        return [s[:cut], s[cut:]]
    rows = []
    for part in s.splitlines(keepends=True) or [""]:
        while len(part) > width:
            cut = max(part.rfind(",", 0, width), part.rfind(" ", 0, width))
            cut = cut + 1 if cut > 0 else width
            rows.append(part[:cut]); part = part[cut:]
        rows.append(part)
    return rows

def svg_card(label, rows, accent="#8b949e", grey=False, alt=None):
    """An inline SVG terminal card. rows: (text, colour[, bo, off]) tuples, escaped here. The width follows the longest row.
    C11: the accessible name is a <title> holding ALL the card's text (alt = [(text, is benchmark output)], one entry per original
    line, unwrapped; default: the rows). Benchmark output in it is bo-marked text content, never an attribute."""
    cols = max([len(label) + 4] + [len(r[0]) for r in rows] + [30])
    w = int(cols * SVG_CW + 2 * SVG_PAD); h = int(SVG_PAD * 2 + 22 + SVG_LH * len(rows))
    bg, fg = ("#1b1d21", "#8b939e") if grey else ("#0b0d10", "#d6dbe1")
    alt = alt if alt is not None else [(r[0], bool(r[2]) if len(r) > 2 else False) for r in rows]
    title = E(label) + (": " if alt else "") + " / ".join(bo(t) if b_o else E(t) for t, b_o in alt)
    out = [f'<svg class="c1ks-svg" role="img" viewBox="0 0 {w} {h}" width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg">'
           f'<title>{title}</title>',
           f'<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="8" fill="{bg}" stroke="{accent}" stroke-opacity=".55"/>',
           f'<text x="{SVG_PAD}" y="{SVG_PAD + 11}" fill="{accent}" font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" font-size="11" '
           f'font-weight="600" letter-spacing="1.5">{E(label)}</text>']
    for i, (t, col, *fl) in enumerate(rows):
        b_o, off = (fl + [False, False])[:2]
        out.append(f'<text x="{SVG_PAD}" y="{SVG_PAD + 22 + SVG_LH * (i + 1) - 4}" fill="{col or fg}" xml:space="preserve" '
                   f'font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" font-size="12"'
                   + (' font-style="italic" class="c1ks-off"' if off else "") + f'>{bo(t) if b_o else E(t)}</text>')
    return "".join(out) + "</svg>"

OFF_SPEC = "#d29922"

def alt_line(x):
    """(text, is benchmark output) for a card's <title>: a transport marker is our own text."""
    return (SC.lmark(x["omitted"]), False) if SC.is_mark(x) else (x, True)

def frame_rows(lines):
    """(text, colour, bo, off) rows. R2: an off-spec line keeps its text, styled off-spec (amber, italic), never replaced."""
    rows = []
    for s in lines:
        if SC.is_mark(s): rows.append((SC.lmark(s["omitted"]), None)); continue  # CB-3/CB-4: our own visible marker, not model text
        k = line_kind(s)
        col = ("#7ee787" if k == "turn" else "#79c0ff" if k == "play" else "#f0b72f" if k in ("reward", "bank", "temper") else "#ffa198" if k == "end"
               else OFF_SPEC if k is None else None)
        rows += [(x, col, True, k is None) for x in wrap_line(s)]
    return rows

def stopped_at(r):
    """The phase a failed new-rules project stopped at, else None. fixes5: the median run's."""
    if not new_rules(r): return None
    m = median_run(r)
    if m is not None: return m["stopped_at_phase"] if m["passed"] is False else None
    if r["project"].get("passed") is not False: return None
    return r["project"].get("stopped_at_phase")

def shots_run_note(r, s):
    """Which run the screenshots show: 'run 2 of 3 (median)'."""
    if not new_rules(r): return None
    n = runs_expected(r)
    if runs_of(r) is None: return f"run 1 of {n}"  # fixes4 report: only run 1 exists
    a = s.get("attempt")
    if a is None: return None
    return f"run {a} of {n} (median)" if runs_done(r) >= n else f"run {a} of {n} (median so far)"

def did_not_build(s, r=None):
    if s["status"] == "no_code" and stopped_at(r): return f"stopped at phase {stopped_at(r)}"
    if s["status"] == "crashed" and s["crash_turn"] is not None:
        return f'crashed on turn {s["crash_turn"]}' if s["crash_turn"] > 0 else "crashed before the first turn"
    return DID_NOT_BUILD.get(s["status"], "unknown")

def model_shots(key, short, col, r):
    """One model's cards: TITLE, then MID and END, or the grey did-not-build card, or the pending note."""
    s = (r or {}).get("shots")
    if not s: return f'<p class="mut c1ks-note">Screenshots pending rerun.</p>'
    if s.get("state") != "ok": return f'<p class="mut c1ks-note">Screenshots unavailable for this report.</p>'
    name = s["name"] if s["name"] else "(no name given)"  # R1: the model's own name, as written
    nocode = s["status"] == "no_code" and stopped_at(r)
    title = [(f'"{name}"' if s["name"] else name, "#f7f7f8", bool(s["name"])), (short, col),
             (f"stopped at phase {stopped_at(r)}, no phase 3 code" if nocode else "built by the model, phase 3 code", None)]
    if new_rules(r):
        head, info = project_status(r)
        bits = [x for x in (head, info) if x]
        if bits: title.append(("project " + " · ".join(bits), None))
        note = shots_run_note(r, s)
        if note: title.append(("screenshots: " + note, None))
    # C1-A: the whole name crosses, so a long one wraps like a transcript line (rows joined = the name); the <title> has it unwrapped
    alt = [(t[0], len(t) > 2 and bool(t[2])) for t in title]
    title = [(x, *t[1:]) for t in title for x in (wrap_line(t[0]) if len(t) > 2 and t[2] else [t[0]])]
    cards = [svg_card("TITLE", title, col, alt=alt)]
    if s["status"] != "ok":
        cards.append(svg_card("DID NOT BUILD", [(f"Did not build: {did_not_build(s, r)}", None)], "#6e7681", grey=True))
    # C1 option A: MID and END stay excerpts of the transcript and are labelled so (the full transcript is not exported: option B)
    if s["mid"]: cards.append(svg_card("MID excerpt" + (f" · fight {s['fight']}" if s["fight"] else ""), frame_rows(s["mid"]), col,
                                       alt=[alt_line(x) for x in s["mid"]]))
    if s["end"]: cards.append(svg_card("END excerpt", frame_rows(s["end"]), col, alt=[alt_line(x) for x in s["end"]]))
    note = (f'{s["invalid"]} of {s["lines"]} transcript lines were not in the spec format (shown in amber italics as written).'
            if s["invalid"] else "")
    if s["mid"] or s["end"]:
        n = len(SC.lreal(s["mid"])) + len(SC.lreal(s["end"]))
        note = (f"MID and END are excerpts: {n} of the {s['lines']} transcript lines." if s["lines"] is not None
                else "MID and END are excerpts of the transcript.") + (" " + note if note else "")
    cap = CAPTION.format(seed=s["seed"] if s["seed"] is not None else SHOW_SEED)
    return ("".join(f'<div class="c1ks-card">{c}</div>' for c in cards)
            + f'<p class="mut c1ks-cap">{E(cap)}' + (f" {E(note)}" if note else "") + "</p>")

def shots_html(cols, rep):
    """Project screenshots under the score table: a closed <details>, model chips as CSS :checked radios (no JS)."""
    if not any(rep): return ""
    items = [(k, short, col, r) for (k, short, _, col, _), r in zip(cols, rep) if r]
    css = (".c1ks summary{cursor:pointer;font-weight:600}.c1ks input{position:absolute;opacity:0;pointer-events:none}"
           ".c1ks-chips{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}"
           ".c1ks-chips label{cursor:pointer;border:1px solid rgba(255,255,255,.15);border-radius:999px;padding:3px 10px;font-size:13px}"
           ".c1ks-chips label i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px}"
           ".c1ks-p{display:none}.c1ks-card{overflow-x:auto;margin:0 0 10px}.c1ks-svg{display:block;max-width:none}"
           ".c1ks-cap,.c1ks-note{font-size:13px;margin:4px 0 0}"
           + "".join(f"#c1ks-{k}:checked~.c1ks-chips label[for=c1ks-{k}]{{background:rgba(255,255,255,.12);border-color:{col}}}"
                     f"#c1ks-{k}:checked~.c1ks-panels .c1ks-p-{k}{{display:block}}"
                     f"#c1ks-{k}:focus-visible~.c1ks-chips label[for=c1ks-{k}]{{outline:2px solid {col}}}" for k, _, col, _ in items))
    radios = "".join(f'<input type="radio" name="c1ks" id="c1ks-{k}"{" checked" if i == 0 else ""}>' for i, (k, *_ ) in enumerate(items))
    chips = '<div class="c1ks-chips">' + "".join(f'<label for="c1ks-{k}"><i style="background:{col}"></i>{E(short)}</label>' for k, short, col, _ in items) + "</div>"
    panels = '<div class="c1ks-panels">' + "".join(f'<div class="c1ks-p c1ks-p-{k}">{model_shots(k, short, col, r)}</div>' for k, short, col, r in items) + "</div>"
    return (f'<section class="wide"><style>{css}</style><details class="c1ks"><summary>Project screenshots</summary>'
            + radios + chips + panels + "</details></section>")

def _wrap(sections):
    btn = '<!--c1k:btn--><button onclick="bshow(\'b-c1k\',this)">Choice 1K</button><!--/c1k:btn-->'
    pane = '<!--c1k:pane--><div id="b-c1k" class="bpane">' + "".join(sections) + "</div><!--/c1k:pane-->"
    return btn, pane

KEEP = re.compile(r"<!--c1k:btn-->.*?<!--/c1k:btn-->|<!--c1k:pane-->.*?<!--/c1k:pane-->", re.S)
def keep(page):
    """The last good (button, pane) from an already built page, or None."""
    m = KEEP.findall(page or "")
    b = next((x for x in m if x.startswith("<!--c1k:btn")), None); p = next((x for x in m if x.startswith("<!--c1k:pane")), None)
    return (b, p) if b and p else None

if __name__ == "__main__":
    if "--fetch" in sys.argv:
        import benchrun  # C6 (fix round 1): a standalone fetch writes state, so it takes the benchtab run lock
        try: _lk = benchrun.acquire()
        except benchrun.Busy as e: print(e); sys.exit(6)
        print("fetch ok" if fetch() else "fetch incomplete (kept last good)")
    print(json.dumps(load(), indent=1))
