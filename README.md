# MudXtra / bench

"Local AI results: one Strix Halo box". Bench has two halves:

- **The page** (`src/`): a Blazor WebAssembly app (.NET 10, MudBlazor 9.15) that reads `results.json` from next to `index.html` and
  draws the cards, tables and charts. Built by `./build.sh`.
- **The backend** (`backend/`): Python scripts that read benchmark reports, merge them with a hand-kept overlay, write `results.json`
  (schema `local-ai-results-2`) and the showcase images, and can ship the finished site to a web host. See `backend/README.md`.

```
 benchmark host --(read only)--> backend/  --> results.json + showcase/  --(optional deploy)--> web host --> browsers
 (Choice 1K, PRIME-2K runs)      fetch, gate,   next to the built page (src/ -> publish/wwwroot)
                                 overlay, export
```

Where to start:

| I want to... | Read |
| --- | --- |
| rebuild everything from a fresh clone and check each step | `REBUILD.md` |
| know what each backend script does, its settings and limits | `backend/README.md`, `backend/config.example.env` |
| know which secrets and private files exist and where they live | `SECRETS.md` |
| build or serve the page | the sections below |

## Which copies are which

- **This repository** is the maintained source: the page, the backend scripts, their tests and these documents.
- The fork `versile2/bench` (`main` at `1817ed91`) is an **older snapshot** of the page and the early backend history. Its history is
  useful for archaeology; it has about 130 backup and bytecode files that are not carried here. It is reference only.
- The scripts the backend came from still run on the operator's machine and are **reference only**; this repo does not track them. The
  differences are the settings, the removal of the machine-specific deploy steps, and the removal of the private generator (below).
- The generator for the separate AI results page is not part of this repo and is being rebuilt separately.

## Left out on purpose

- The AI results page generator and everything that depended on it (its tests, its scrubber, the shim between them).
- The Choice 1K showcase deploy script, the site patch and render helpers, and the original design notes.
- Sample data and real report fixtures. Every fixture here is synthetic (`backend/fixtures/gate/README.md`).
- Backup files and bytecode caches, the live state folder, the overlay and the memory file.

## Stage 2 (TODO, not started)

The list lives in `REBUILD.md`, "Stage 2". In short: capture of the served site on the deploy host and the reverse proxy; the real
deploy path against a throwaway container; the scheduled automation and the alert notification hook; a `pct`-free deploy path.
Nothing in this repository installs or schedules anything.

## Build

```bash
./build.sh            # publishes src/ResultsPage.csproj (Release) into ./publish ; the site is ./publish/wwwroot
```

- Needs the .NET 10 SDK on `PATH` (or set `DOTNET=/path/to/dotnet`). Tested with SDK 10.0.116 and runtime pack 10.0.16, which the
  project pins. `BENCH_LOCAL_CACHE=1` keeps the SDK home and NuGet packages inside this folder.
- Runtime dependencies are only the two `Microsoft.AspNetCore.Components.WebAssembly` packages and MudBlazor.
- `build.sh` stamps `css/app.css`, `js/page.js` and the MudBlazor CSS/JS in `index.html` with `?v=<sha256, 12 hex>` so a changed file
  gets a new URL at once (the host caches the unfingerprinted names for 4 hours; `index.html` itself is not cached).
- The build needs no feed. The published app carries a saved copy of the results (`src/Data/snapshot.json`) and the production marker
  `src/Data/build-production.txt`. `tools/build-nosnap.sh` makes a test-only build without the saved copy
  (marker `build-test-nosnap`); never deploy it.

## Serve

Any static web server works. Serve `publish/wwwroot` at the site root or under a nested folder: `index.html` uses a relative
`<base href="./">`, so `/`, `/a/b/` and `/a/b/index.html` all show the same page.

To show live data put a `results.json` next to `index.html`. The page then:

- fetches `results.json` with `no-store` on load and every 60 seconds, and redraws only when the bytes change;
- keeps the last good copy if a later fetch fails and says so in the status line;
- falls back to the saved copy inside the app when the first fetch fails.

The schema is `local-ai-results-2`. Scores the page shows are the ones the feed states; where a field is absent the page keeps its
older behaviour (pct from `passed/total` only when `pct` and `score_pct` are both missing; a Choice 1K bar tick derived from
the bars; a verdict shown only when every shown part agrees; a progress bar from `done/total`). It never invents a finished score.

## Colour theme

The app bar has a System / Light / Dark menu. The choice is stored in `localStorage` under `bench.theme` (`system`, `light` or
`dark`; anything else, or storage that is missing or blocked, means System). `index.html` applies it before the first paint as
`<html data-theme="light|dark" data-theme-choice="...">`; `css/app.css`, the native `color-scheme` and the MudBlazor palette all
follow that one resolved value. Only System follows the operating system, and an operating-system change is never saved.

## Tests

```bash
./build.sh
node tools/theme-smoke.mjs                      # colour choice: headless Chrome via tools/cdp.mjs, no packages
EVIDENCE=/tmp/theme-evidence node tools/theme-smoke.mjs   # also writes screenshots and theme-smoke.json
node tools/theme-smoke.mjs --core               # only: a stored choice beats the operating system on load
MOUNT=/nested/deeper/ node tools/theme-smoke.mjs --core   # same, served from a nested URL
```

`tools/verify.mjs`, `compare.mjs` and `subfolder.mjs` are the older page checks (see the comment at the top of each). All of
them need Chrome at `/usr/bin/google-chrome`.

`node tools/memory-smoke.mjs http://127.0.0.1:8488/` checks a locally served build with an IQ3 `qwen4gsq` fixture
(58.1 GB total, 16.9 GB GPU, 41.2 GB RAM) and an older `flint11` entry with 29.2 GB total only. Set `EVIDENCE` to save
light and dark screenshots. Optional `--boundaries` checks `qwen4gsq` at 3 GB RAM, `qwen` below 3 GB, `stock` at
3.01 GB and `stockqwen` with only GPU data. Keep fixture files out of the production build.
