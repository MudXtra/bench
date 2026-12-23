"""Where the Bench backend keeps its files.

One place decides every default. Nothing here points at a particular machine: the defaults are folders inside this repo
(`backend/state/`, ignored by git) so a fresh clone can run the tests and a fixture export without any setup.
A real install sets BENCH_STATE_DIR (and the per-file variables named in config.example.env) to its own folders.

Every script that used to build a path from the home directory reads it from here instead. The environment variable names
the scripts already had (CHOICE1K_STATE, CHOICE1K_SC_STATE, BENCH_OVERLAY, BENCH_OUT, BENCH_APP, BENCH_LOCK, ...) still work.
"""
from __future__ import annotations

import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def env_path(name: str, default: Path) -> Path:
    """The path in environment variable `name`, or `default` when it is unset or empty."""
    v = os.environ.get(name)
    return Path(v) if v else Path(default)


# Everything the backend writes or reads at run time lives under this folder unless a per-file variable says otherwise.
STATE_DIR = env_path("BENCH_STATE_DIR", HERE / "state")


def state(name: str) -> Path:
    """STATE_DIR / name."""
    return STATE_DIR / name


# The built static site (what ./build.sh publishes). bench_export deploys this plus results.json and showcase/.
APP_DIR = env_path("BENCH_APP", REPO / "publish" / "wwwroot")
# The saved copy of the data inside the site (read by the --parity check).
SNAPSHOT = env_path("BENCH_SNAPSHOT", REPO / "src" / "Data" / "snapshot.json")
