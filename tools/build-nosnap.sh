#!/usr/bin/env bash
# Round 3 (test only): builds ./site-nosnap, the same app WITHOUT the saved copy (snapshot.json) and WITHOUT results.json, so
# verify.mjs (NOSNAP_BASE) can show the error screen. Builds from a copy of src in ./.nosnap so the real build's obj/ is untouched.
# Never deploy site-nosnap.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ "${BENCH_LOCAL_CACHE:-}" = 1 ]; then export DOTNET_CLI_HOME="$HERE/.dotnet-home" NUGET_PACKAGES="$HERE/.nuget-packages"; fi
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 MSBUILDDISABLENODEREUSE=1
DOTNET="${DOTNET:-dotnet}"
rm -rf "$HERE/.nosnap" "$HERE/site-nosnap"
mkdir -p "$HERE/.nosnap"
(cd "$HERE" && tar --exclude='src/bin' --exclude='src/obj' -cf - src) | tar -xf - -C "$HERE/.nosnap"
"$DOTNET" publish "$HERE/.nosnap/src/ResultsPage.csproj" -c Release -o "$HERE/.nosnap/publish" -nodeReuse:false -p:UseSharedCompilation=false -p:BenchNoSnapshot=true
mkdir -p "$HERE/site-nosnap"
cp -a "$HERE/.nosnap/publish/wwwroot/." "$HERE/site-nosnap/"
rm -f "$HERE/site-nosnap/results.json"
echo "Test-only site (no saved copy, no results.json): $HERE/site-nosnap/index.html"
