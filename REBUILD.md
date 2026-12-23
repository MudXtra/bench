# Rebuild Bench from a fresh clone

Every step has a check, "you know it worked when ...". Everything here runs on one machine. Nothing contacts a benchmark host or a deploy
host, and nothing is installed or scheduled. The clone needs access to the private repository; after that, no Bench secrets are
needed for the fixture checks. Expected downloads are the clone, the NuGet packages, and the nginx image if it is not already cached.

Two things are **not** covered, and are marked so where they come up: a real install (step 9) and stage 2 (the last section).

## 0. What you need

| Tool | Why | Check |
| --- | --- | --- |
| `git`, `bash`, `curl` | clone, `build.sh`, the smoke test | `git --version`, `curl --version` |
| Python 3.12 or newer (written and tested on 3.14) | backend and tests | `python3 --version` |
| .NET 10 SDK (10.0.100 or a later 10.0.x feature band) | the page | `dotnet --list-sdks` shows a `10.0.` line |
| Docker with a **local** daemon, and the image `nginx:1.28-alpine` already pulled | the static smoke test (step 6) | `docker image inspect nginx:1.28-alpine > /dev/null` |
| Node 20 or newer and Google Chrome at `/usr/bin/google-chrome` | browser checks only (steps 6 and 7) | `node --version` |

`global.json` pins the SDK to 10.0.x (`rollForward: latestFeature`, no prerelease). If your default `dotnet` is a newer major version,
the build stops with a message about the pinned SDK: put a .NET 10 install first on `PATH` and set `DOTNET_ROOT` to it, for example
`export DOTNET_ROOT=$HOME/.dotnet PATH=$HOME/.dotnet:$PATH`.

The nginx tag is `nginx:1.28-alpine`. It is only a static file server for the smoke test; any nginx image that serves a folder will do,
but the steps below are written and checked with this one. If it is not on the machine, `docker pull nginx:1.28-alpine` once (the
smoke test itself never pulls).

## 1. Clone

The repository is private: you need GitHub access to it (for example `gh auth login`, or an SSH key or credential helper).

```bash
git clone https://github.com/MudXtra/bench.git bench
cd bench
git log --oneline -3
```

You know it worked when `git log` prints commits and `ls` shows `README.md REBUILD.md SECRETS.md backend build.sh global.json src tools`.
To test a pull request before it is merged, check out its branch before continuing. Run every step below from this `bench` folder.

## 2. Backend tests (no setup, no network)

```bash
HOME="$(mktemp -d)" python3 -B -m unittest discover -s backend -p 'test_*.py'
```

You know it worked when the last lines read `OK (skipped=1)` (the skipped module is the grader cross-check, which needs
`BENCH_P2K_GRADE_DIR`) and the number after `Ran` is a few hundred. Any `FAILED` or `ERROR` is a real problem.
The deploy tests run the real deploy scripts against a temporary folder through a fake `pct` and a throwaway wrapper script; the nginx
test is skipped automatically when `/usr/sbin/nginx` does not exist.

## 3. Build the page

```bash
./build.sh
```

To check the ordinary Blazor toolchain separately, run this from the repository root:

```bash
( cd src && dotnet restore && dotnet build -c Release && dotnet publish -c Release -o ../publish-plain )
test -f publish-plain/wwwroot/index.html
node tools/theme-smoke.mjs publish-plain/wwwroot --core
```

You know the plain publish works when both browser probes pass. It does not add the four cache-busting stamps. Do not add
`--no-build` to `publish`: the output then has no import map and the page does not start.

You know it worked when it ends with `Site ready (...)` and `publish/wwwroot/index.html` exists. `grep -c '?v=' publish/wwwroot/index.html`
shows the four stamped assets (`css/app.css`, `js/page.js`, and the two MudBlazor files).

## 4. Make a synthetic `results.json`

```bash
python3 -B backend/fixture_export.py "$PWD/publish-fixture"
```

You know it worked when it prints `results.json: ... (NNNNN bytes)` and `publish-fixture/current/results.json` and
`publish-fixture/current/showcase/` exist. The data is invented; it is the same data the tests use.

## 5. Stage the synthetic site in a new scratch folder

```bash
STAGE="$(mktemp -d)"                          # a new, empty folder; nothing existing is removed or overwritten
cp -r publish/wwwroot/. "$STAGE/"
cp -r publish-fixture/current/. "$STAGE/"
chmod -R a+rX "$STAGE"                        # the nginx container's user must be able to read it
ls "$STAGE"
```

You know it worked when `ls` shows `index.html`, `results.json`, `showcase` and `_framework`.

## 6. Serve it from a throwaway Docker container and look (static fixture only)

This is a **static fixture deployment**: one stock nginx container serving the staged synthetic folder read-only on `127.0.0.1`. It is
not the real deploy path. It does not use `pct`, the stack folder, the release folders, the proxy or any scheduler; those are stage 2 and
were not run.

Check that Docker is local, then start the container, read the port, test, and remove exactly that container:

```bash
[ -z "${DOCKER_HOST:-}" ] || echo "DOCKER_HOST is set: stop, this must be the local daemon"
case "$(docker context inspect --format '{{.Endpoints.docker.Host}}')" in unix://*) echo "local docker: ok";; *) echo "NOT a local docker: stop";; esac

IMAGE=nginx:1.28-alpine
CID="$(docker run -d --pull=never --name "bench-smoke-$$" -p 127.0.0.1::80 -v "$STAGE":/usr/share/nginx/html:ro "$IMAGE")"
PORT="$(docker port "$CID" 80/tcp | head -n 1 | sed 's/.*://')"
echo "container $CID on 127.0.0.1:$PORT"

curl -sf "http://127.0.0.1:$PORT/" | grep -c '<base href'
curl -sf "http://127.0.0.1:$PORT/results.json" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["schema"], len(d["models"]))'
```

- `--pull=never` means a missing image fails instead of downloading. `-p 127.0.0.1::80` publishes only on the loopback address, on a
  port Docker picks. The folder is mounted read-only, and it holds only the staged synthetic site.
- You know it worked when the first `curl` prints `1` (the page's `index.html`) and the second prints `local-ai-results-2 19`.

To see the page in a browser (optional). The fixture's moment is 2026-01-01 12:00 UTC, and the page shows it in the viewer's time zone, so
**the clock time on screen depends on the zone**: compare the date and the model count, not the clock time. Chrome in UTC shows
"Jan 1, 12:00 PM":

```bash
TZ=UTC /usr/bin/google-chrome --headless=new --no-sandbox --disable-gpu --virtual-time-budget=20000 --dump-dom "http://127.0.0.1:$PORT/" \
  | python3 -c 'import re,sys; t=re.sub(r"<!--.*?-->|<[^>]+>","",sys.stdin.read(),flags=re.S); t=re.sub(r"\s+"," ",t); print("\n".join(re.findall(r"Results from Jan 1, [0-9:]+ [AP]M|19 models have taken the Choice 1K screen so far",t)))'
```

You know it worked when that prints a `Results from Jan 1, ...` line and `19 models have taken the Choice 1K screen so far`. (Or open
`http://127.0.0.1:$PORT/` in your own browser while the container runs.)

Clean up this exact container, and the staged folder:

```bash
docker rm -f "$CID"
docker ps -a --filter "name=bench-smoke-$$" --format '{{.Names}}'     # prints nothing
rm -rf "$STAGE"
```

## 7. Browser checks on the built page (need Node and Chrome)

```bash
node tools/theme-smoke.mjs publish/wwwroot --core
```

The script starts its own loopback server and its own headless Chrome. You know it worked when it prints two `PASS core:` lines and
`2/2 passed`. The full run (`node tools/theme-smoke.mjs publish/wwwroot`) also checks the System / Light / Dark menu.

## 8. The backend fails closed, and a refused deploy changes nothing locally

With nothing configured, a deploy stops before it reads, builds, contacts or writes anything, and it stops before the run lock is taken,
so it does not even create the state folder or the lock file:

```bash
T="$(mktemp -d)"
env -i PATH="$PATH" HOME="$T" BENCH_STATE_DIR="$T/state" python3 -B backend/bench_export.py --deploy --dry-run; echo "exit=$?"
ls -A "$T"          # prints nothing: no state folder, no lock
```

You know it worked when it prints `BENCH DEPLOY REFUSED: deploy settings missing: BENCH_DEPLOY_CT, BENCH_DEPLOY_STACK, BENCH_TRUST_ROOT ...`,
then `exit=4`, and `ls -A` prints nothing. (`backend/test_deploy_config.py` covers the same, including settings that are present but
malformed, a missing or unrunnable `BENCH_DEPLOY_CMD`, and a missing scrub-pattern file.)

Not part of this local proof: `--deploy --dry-run` **with the settings filled in** runs `BENCH_DEPLOY_CMD` to list the deploy host
(read only, but it does contact the host through your wrapper). Do not run it on a laptop without a wrapper you trust; the tests use a
throwaway local wrapper instead.

### Try the refresh hook with a harmless transport (no deploy)

`prime2k_bench_refresh.py` updates the overlay's case count from the benchmark host's status and, unless told not to, runs a deploy.
This tries only the first half, with a stand-in transport that prints an invented status and runs nothing it is sent:

```bash
T="$(mktemp -d)"
echo '{"models": {"example": {"prime2k": {"status": "queued"}}}}' > "$T/overlay.json"
env -i PATH="$PATH" HOME="$T" BENCH_STATE_DIR="$T/state" BENCH_OVERLAY="$T/overlay.json" \
  BENCH_REMOTE_CMD="$PWD/backend/fixtures/refresh/fake-bench-host.sh" \
  BENCH_REFRESH_KEY=example BENCH_REFRESH_RUN=example-run BENCH_REFRESH_TOTAL=100 \
  BENCH_P2K_RUN_UNIT=example.service BENCH_P2K_FOLLOW_UNIT=example-follow.service BENCH_P2K_EXEC=p2k \
  python3 -B backend/prime2k_bench_refresh.py --no-deploy
cat "$T/overlay.json"
```

You know it worked when it prints `overlay 40 of 100` and the overlay holds `"status": "running"` and `"progress": {"done": 40, "total": 100}`.
`--no-deploy` is what keeps it local: without it the script would start `bench_export.py --deploy`. No scheduler is installed or needed.

## 9. A real install (**not tested here**)

Needs a benchmark host, a deploy host and your own wrapper commands. Follow `backend/README.md`, "Configure for a real install".
Run `python3 -B backend/bench_export.py --deploy --dry-run` and read the plan first (see the note in step 8: it contacts the deploy host).

## What the checks above did and did not prove

Proven on a plain machine by steps 1 to 8: the tests pass, the page builds, a synthetic `results.json` is produced, and a stock nginx
container serves the staged synthetic site on loopback (schema `local-ai-results-2`, 19 models); a deploy with missing settings is
refused with no local change; the refresh hook updates an overlay through a stand-in transport.

**Not tested, and untouched:** any real fetch from a benchmark host; any real deploy; the `pct` container tools, the stack and release
folders and the nginx container on a real deploy host; the reverse proxy; any scheduler; the private scrub patterns; the grader
cross-check test; `--deploy --dry-run` with real settings. The plain Docker smoke above is a static fixture deployment, not a test of
the real deploy.

## Stage 2 (TODO, not started)

- Capture the site as it is served on the deploy host and behind the reverse proxy, and compare it byte for byte with a rebuild.
- Run the real deploy path against a throwaway container with the real tools (`pct` or a replacement), the stack and release folders, and
  the proxy in front, and check the served bytes.
- The scheduled automation that runs fetch, gate and export, the half-hourly refresh (`prime2k_bench_refresh.py` without
  `--no-deploy`), and the notification hook for `prime2k_watch.py` alerts. Nothing is installed or scheduled by this repository.
- A deploy path for hosts that are not Proxmox containers.
