# Secrets and private files

This file lists names and places only. **No value, token, key prefix, address or password manager reference with a real item id belongs
in this repository, in a commit message, in a log or in a chat.** If you find one, treat it as leaked: rotate it, then remove it.

Nothing in this repository needs a secret to build the page, run the tests, or make a synthetic `results.json`.
The items below are needed only for a real install.

| Name | What it is | Where it lives (never in the repo) | Used by | Needed for |
| --- | --- | --- | --- | --- |
| `BENCH_REMOTE_CMD` access | The login (key or agent) the wrapper command uses to run a read-only script on the benchmark host | The operator's SSH key or agent, and the wrapper script the variable names, outside the repo | `choice1k.py`, `c1k_showcase.py`, `prime2k_gate.py`, `prime2k_watch.py`, `prime2k_bench_refresh.py` | Fetching Choice 1K / PRIME-2K reports |
| `BENCH_DEPLOY_CMD` access | The login the wrapper command uses to run the deploy script on the deploy host (needs enough rights to run container tools there) | Same: the operator's key or agent and the wrapper script, outside the repo | `bench_export.py --deploy` | Shipping the site |
| `BENCH_SCRUB_PATTERNS` file | Your private regular expressions (host names, people, code names). Not a credential, but it names what you want kept out of public pages, so it is private | A path you choose outside the repo, readable only by the account that runs the backend | `bench_scrub.py`, `c1k_showcase.py`, `bench_export.py` | Any live shipment (refused without it) |
| The configured copy of `config.example.env` | Host ids, folder paths, run names | A private place outside the repo | all backend scripts | Any live use |
| The deploy host's own access (container id, stack folder, trust root) | Settings, not secrets, but they identify the machine | Inside the private copy of the config | `bench_export.py` | Shipping the site |
| The grader's judge keys (the grader's config names an environment variable for them) | API keys the PRIME-2K grader uses to call its judges | With the PRIME-2K grader project, not with Bench. Bench never reads them. | none in this repo | none here |
| The overlay (`state/bench-overlay.json`) and memory file (`state/bench-memory.json`) | Hand-kept data and notes about the benchmark box | `BENCH_STATE_DIR` (default `backend/state/`, ignored by git), backed up by the operator | `bench_export.py`, `prime2k_*` | Any real export |

Not used by this repository, and not needed: the sealed release keys, any restricted or unsafe-question data, and any account of the
web host's CDN.

## Rules the code enforces

- The feed copies only whitelisted fields from a report; judge settings, certificate paths and key variable names are dropped
  (`test_prime2k_feed.py`, the unsafe-profile test).
- A live `--deploy` stops when `BENCH_SCRUB_PATTERNS` is missing or malformed.
- With a channel variable unset, the script stops and names the variable; there is no default command and no fallback to a live setting.

## Before you push

Scan the tree and the commit messages for secret-looking values (keys, bearer strings, long random strings, addresses on your own
network, password manager references with real ids), for example with a secret scanner run over `git log -p` and the working tree.
The generic patterns in `backend/bench_scrub.py` are a starting point for a `grep`, not a replacement for a scanner.
