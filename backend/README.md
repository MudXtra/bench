# Bench backend

The Python half of Bench. It reads benchmark reports from a benchmark host, keeps small caches, merges them with a hand-kept
overlay, writes `results.json` (schema `local-ai-results-2`) and the showcase images beside it, and can ship the finished site to a
web host. The page that draws it is the Blazor app in `../src`.

Plain Python 3 (tested on 3.14; standard library only), no packages to install. Nothing here runs on its own: every script is started
by hand or by a scheduler you set up, and every machine it can reach is named in a setting you provide (`config.example.env`).
**Nothing contacts a machine unless you set the matching variable.** An unset variable stops the script with a message that names it.

## What is in this folder

| File | Job |
| --- | --- |
| `bench_paths.py` | Every default folder (`BENCH_STATE_DIR`, default `backend/state/`, ignored by git). |
| `bench_transport.py` | The two outgoing channels: `BENCH_REMOTE_CMD` (benchmark host, read only) and `BENCH_DEPLOY_CMD` (deploy host). No shell, no default. The deploy channel also needs the scrub patterns and raises on a nonzero exit status. A small byte-batching helper for pushes. |
| `bench_scrub.py` | The asset and note scanner: built-in generic checks plus your private pattern file (`BENCH_SCRUB_PATTERNS`). Report only; fails closed before a live shipment. |
| `choice1k.py` | Choice 1K: the model list and details, the fetch from the benchmark host, validation, the cache, and the results table. |
| `c1k_showcase.py` | The Choice 1K showcase: pulls the pages and screenshots the models built, caches them by content hash, scans the pages. |
| `prime2k_gate.py` | PRIME-2K "complete before publish" gate: `check`, `mark-done`, `selftest`. |
| `prime2k_feed.py`, `prime2k_verdict.py` | Copy a PRIME-2K report into the overlay's feed fields; recompute and check the pass/fail verdict. |
| `prime2k_watch.py` | Notify-only watcher for a running PRIME-2K answer run. Never starts, resumes or stops a run. |
| `prime2k_bench_refresh.py` | Refresh the public case count of the run being followed and redeploy if it changed. |
| `bench_export.py` | Builds the release (`results.json` + `showcase/`), writes it locally, and with `--deploy` ships it. |
| `benchrun.py` | The one shared run lock and the isolated "bench step" a scheduler calls. |
| `fixture_export.py` | Writes a complete **synthetic** release from the made-up test fixtures. Needs no setup. |
| `config.example.env`, `scrub-patterns.example.json` | Settings and pattern-file templates with placeholders only. |
| `test_*.py`, `test_support.py`, `fixtures/gate/` | The tests and their synthetic helpers. |

## Data flow

```
 benchmark host (Choice 1K and PRIME-2K runs, reports)
        |  BENCH_REMOTE_CMD   (script on stdin, read only)
        v
 choice1k.py --fetch  ->  state/choice1k.json, state/choice1k-showcase*.json, state/choice1k-showcase/ (cache)
 prime2k_gate.py / prime2k_feed.py / prime2k_bench_refresh.py  ->  state/bench-overlay.json  (also hand-edited)
                                                       state/bench-memory.json (hand-edited)
        |
        v
 bench_export.py   build -> state/out/releases/<stamp>/{results.json, showcase/...}   and   state/out/current -> that release
        |  --deploy: BENCH_DEPLOY_CMD (script on stdin), guards, hard-link copy, sha256 check, atomic link swap
        v
 deploy host: nginx container serving  <stack>/www/current  (the built site from ../publish/wwwroot + results.json + showcase/)
```

The scheduler that drives these (not in this repo) is expected to take the shared run lock (`state/benchtab-run.lock`), fetch, then call `benchrun.bench(deploy_too)`; the standalone
entry points that write state (`choice1k.py --fetch`, `bench_export.py`, `prime2k_gate.py mark-done`) take the same lock and exit 6 when
another run holds it.

## Run the tests

From the repository root, with no setup and nothing configured:

```bash
HOME="$(mktemp -d)" python3 -B -m unittest discover -s backend -p 'test_*.py'
```

- A scratch `HOME` keeps a test from reading a real home folder. The tests use only temporary folders, fixtures in this repo, a fake
  `pct`, throwaway local wrapper scripts standing in for the two transport commands, and (when `/usr/sbin/nginx` exists) a throwaway
  nginx on 127.0.0.1. No test runs a real transport.
- `test_deploy_config.py` holds the defensive checks on settings: malformed values, a missing or unrunnable deploy command, a missing
  scrub file, a transport that exits nonzero, and a refresh that gets partial output.
- `test_prime2k_verdict.py` cross-checks against the PRIME-2K grader's `report.py`, a different project. It is skipped unless
  `BENCH_P2K_GRADE_DIR` points at that project's `grade/` folder.
- The fixtures are synthetic: `fixtures/gate/README.md` explains. `test_support.py` holds the fake chart function, the fake `pct`, a
  throwaway scrub pattern file and a synthetic PRIME-2K report.

## Make a synthetic `results.json`

```bash
python3 -B backend/fixture_export.py /tmp/bench-synthetic
# -> /tmp/bench-synthetic/current/results.json and /tmp/bench-synthetic/current/showcase/...
```

Copy `current/*` next to the built site's `index.html` and serve it (see `../REBUILD.md`, step 5).

## Configure for a real install

1. Copy `config.example.env` to a private place outside the repo and fill in the commented lines you need.
2. Copy `scrub-patterns.example.json` to a private place, write your own patterns, and point `BENCH_SCRUB_PATTERNS` at it.
3. Write the two small wrapper commands `BENCH_REMOTE_CMD` / `BENCH_DEPLOY_CMD` name (they receive a shell script on standard input).
4. Run `python3 -B backend/bench_export.py` (local export only) and look at `state/out/current/results.json`.
5. Run `python3 -B backend/bench_export.py --deploy --dry-run` and read the plan before any real `--deploy`.

`../SECRETS.md` lists every secret and private file by name and where it lives. None is in this repo.

### The scrub patterns and the private file

`bench_scrub.py` has two built-in generic checks ("secret-like" strings and "internal path" shapes). Anything that only makes
sense for one site (host names, people, code names) is kept in your pattern file instead. The scan only reports: a match is listed, never
blocks. What is required is the file itself: the default deploy runner (`bench_transport.run_deploy`, used by `--deploy` and by a library
caller that passes no runner of its own) refuses to start while `BENCH_SCRUB_PATTERNS` is unset, missing, unreadable or malformed, and
`bench_export.py` checks that before it reads, builds or writes anything. A local export without `--deploy` just logs that the scan was
skipped. The error messages name the setting and the position of a bad entry; they never print the path or a pattern.

### Deploy (what it does and what it assumes)

Before anything is read, built or written, `bench_export.py --deploy` checks its settings (and `--deploy` on the command line does it
before the run lock is taken, so a refusal leaves no file behind):

- `BENCH_TRUST_ROOT` and `BENCH_DEPLOY_STACK`: normalized absolute paths of plain characters (letters, digits, `. _ -` and `/`; no `.` or
  `..` folder, no `//`, no trailing `/`, no spaces or shell characters); the trust root is not `/`; the stack is the trust root or inside it
  (compared whole folder by whole folder).
- `BENCH_DEPLOY_CT`: a positive whole number in plain digits. `BENCH_OWNER_UID`: a whole number from 0 up in plain digits (default 0).
- `BENCH_DEPLOY_CMD` (when no runner is passed in): splits into a command whose program can be run.
- `BENCH_SCRUB_PATTERNS`: loads (see above).

These values are written, unquoted, into shell text that runs on the deploy host, which is why they are held to plain data. A message
names the setting and never repeats its value. If the transport exits with a nonzero status the deploy stops at that script with exit 5
(or 4 when the exit came from the deploy container's own safety guard), whatever the script printed first.

`bench_export.py --deploy` checks the folders on the deploy host from `BENCH_TRUST_ROOT` down to the releases folder (real directory,
owner `BENCH_OWNER_UID`, not group/other writable), copies the current release with hard links, pushes only changed files to temporary
names and renames them into place, verifies every file's sha256 against the local manifest, swaps the `current` link atomically, and
keeps the last three releases. `--dry-run` lists read-only, writes the plan under `BENCH_DEPLOY_DIR` and ships nothing, **but it runs
`BENCH_DEPLOY_CMD` to read the deploy host, so it does contact the host through your wrapper** (and needs the scrub patterns): it is not
part of the local fixture proof in `../REBUILD.md`. The compose
and nginx change that serves `www/current` is prepared for you to apply by hand; the script does not apply it.

## Known limits

- The deploy scripts call `pct exec` and `pct push` (Proxmox container tools) on the deploy host. A different host type needs those
  lines changed (`bench_export.py`, search for `pct`). The tests use a fake `pct` (`test_support.FAKE_PCT`).
- The text that runs on the benchmark host assumes a Linux host with `python3`, `sh`, and (for PRIME-2K) `systemctl` and the suite
  command named by `BENCH_P2K_EXEC` (a plain command line: words of letters, digits and `. _ / : @ = + -` separated by single spaces; it is
  pasted into the remote script as text, so quotes and shell characters are refused). The suite's own command line (`p2k run|coding
  --name <run>`) is how a run is recognised; that is the suite's input protocol, not this host's layout. Two further signs depend on a
  host's layout and are optional settings, unset by default: `BENCH_P2K_FOLLOW_SCRIPT` (the file name of a helper script started as
  `<script> <run> ...`) and `BENCH_P2K_RUN_DIR_PREFIX` (the start of a per-run folder, `<prefix><run>/`). `prime2k_watch.py --follow`
  and the gate use them when set.
- `prime2k_bench_refresh.py` ends its remote script with a marker and uses the answer only when the transport exited 0 and the marker is
  there; a partial answer changes nothing.
- The model list for Choice 1K (`choice1k.MODELS`, `INFO`, and the description texts) is code, not data. A new build is a code edit.
- The Choice 1K table code takes a chart function as an argument (`choice1k.tab(bars)`); the chart renderer that page used is not
  part of this repo. The tests pass a plain stand-in (`test_support.fake_bars`).
- The generator for the separate AI results page is not part of this repo and is being rebuilt separately. Tests that depended on
  it, and the `public` scrubber it used, are left out (see "Left out" in `../README.md`).
- `prime2k_gate.GRADES_FROM_RE` matches the folder layout the PRIME-2K grader prints in its report header; it is a text match only.
- Stage 2 hooks (the capture of the served site and the scheduled automation) are not started: see the TODO list in `../README.md`.
