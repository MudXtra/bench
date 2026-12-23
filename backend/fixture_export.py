#!/usr/bin/env python3
"""Write a synthetic Bench release (results.json plus its showcase images) from the same made-up fixtures the tests use.

    python3 backend/fixture_export.py OUTDIR

It reads nothing from a real state folder, contacts no machine and needs no configuration: every number, name and image
is invented. OUTDIR gets `releases/<stamp>/results.json` (+ files) and a `current` link to it. To look at it, copy
`OUTDIR/current/*` next to the built site's index.html (see REBUILD.md)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_export as BX  # noqa: E402
import test_bench_export as T  # noqa: E402


class _Fixture(T.TmpBase):
    def runTest(self):  # never run by a test runner; only here so TmpBase can be built
        pass


def main(argv):
    if len(argv) != 2:
        print(__doc__); return 2
    out = Path(argv[1]).resolve()
    f = _Fixture(); f.setUp()
    try:
        data, sc, ov = f.fixtures()
        doc, files = BX.build(data, sc, ov, now="2026-01-01T12:00:00Z")
        rel = BX.write_local(doc, files, out)
    finally:
        f.doCleanups()
    print(f"synthetic release: {rel}")
    print(f"results.json: {rel / 'results.json'} ({(rel / 'results.json').stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
