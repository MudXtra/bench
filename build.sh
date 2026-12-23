#!/usr/bin/env bash
# Publishes the static site into ./publish/wwwroot. No feed or exporter data is needed or staged.
# SDK: .NET 10 (tested with 10.0.116, runtime pack 10.0.16). Use $DOTNET to pick a specific dotnet, else the one on PATH.
# BENCH_LOCAL_CACHE=1 keeps the SDK home and NuGet packages inside this folder (.dotnet-home, .nuget-packages).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ "${BENCH_LOCAL_CACHE:-}" = 1 ]; then
    export DOTNET_CLI_HOME="$HERE/.dotnet-home"
    export NUGET_PACKAGES="$HERE/.nuget-packages"
fi
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 MSBUILDDISABLENODEREUSE=1
DOTNET="${DOTNET:-dotnet}"
command -v "$DOTNET" >/dev/null || { echo "dotnet not found (install the .NET 10 SDK or set DOTNET)" >&2; exit 4; }

rm -rf "$HERE/publish"
"$DOTNET" publish "$HERE/src/ResultsPage.csproj" -c Release -o "$HERE/publish" -nodeReuse:false -p:UseSharedCompilation=false

# Cloudflare caches the unfingerprinted assets for 4 h (max-age=14400) while index.html is not cached, so index.html names
# them with ?v=<content sha256, 12 hex>. A changed file gets a new URL at once; no purge needed.
W="$HERE/publish/wwwroot"
for a in css/app.css js/page.js _content/MudBlazor/MudBlazor.min.css _content/MudBlazor/MudBlazor.min.js; do
    [ -f "$W/$a" ] || { echo "missing $a" >&2; exit 3; }
    v=$(sha256sum "$W/$a" | cut -c1-12)
    grep -q "\"$a\"" "$W/index.html" || { echo "index.html does not reference $a" >&2; exit 3; }
    sed -i "s#\"$a\"#\"$a?v=$v\"#" "$W/index.html"
done
echo "Site ready (no results.json; put one next to index.html to use live data): $W/index.html"
