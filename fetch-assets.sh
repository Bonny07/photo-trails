#!/usr/bin/env bash
# Download the public datasets and fonts the build needs.
# Nothing here is committed to the repository; run this once after cloning.
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p assets/fonts

say() { printf '\033[2m%s\033[0m\n' "$*"; }
get() { curl -fsSL --retry 3 --retry-delay 2 -o "$1" "$2"; }

# --- Basemap: Natural Earth country borders (public domain) -----------------
# 1:50m is the world-level layer; 1:10m supplies detailed coastlines that the
# build clips to the regions your photos actually cover.
if [ ! -s assets/ne_50m_countries.geojson ]; then
  say "· Natural Earth 1:50m borders (2.9 MB)"
  get assets/ne_50m_countries.geojson \
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson"
fi
if [ ! -s assets/ne_10m_countries.geojson ]; then
  say "· Natural Earth 1:10m borders (13 MB)"
  get assets/ne_10m_countries.geojson \
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_0_countries.geojson"
fi

# --- Place names: GeoNames cities5000 + country table (CC BY 4.0) -----------
if [ ! -s assets/cities5000.txt ]; then
  say "· GeoNames cities5000 (5.3 MB compressed)"
  get assets/cities5000.zip "https://download.geonames.org/export/dump/cities5000.zip"
  unzip -o -q assets/cities5000.zip -d assets
  rm -f assets/cities5000.zip
fi
if [ ! -s assets/countryInfo.txt ]; then
  say "· GeoNames countryInfo"
  get assets/countryInfo.txt "https://download.geonames.org/export/dump/countryInfo.txt"
fi

# --- Type: Fraunces + Space Mono, Latin subsets (SIL OFL 1.1) --------------
# Static subset URLs pinned so builds are reproducible and need no Google
# Fonts CSS round-trip. The licence itself is vendored at licenses/OFL-1.1.txt
# rather than fetched, so compliance never depends on the network.
FRAUNCES_WOFF2="https://fonts.gstatic.com/s/fraunces/v38/6NUu8FyLNQOQZAnv9bYEvDiIdE9Ea92uemAk_WBq8U_9v0c2Wa0K7iN7iQcIfJD58njt0oc7qv8oRcTn.woff2"
MONO400_WOFF2="https://fonts.gstatic.com/s/spacemono/v17/i7dPIFZifjKcF5UAWdDRYEF8RXi4EwQ.woff2"
MONO700_WOFF2="https://fonts.gstatic.com/s/spacemono/v17/i7dMIFZifjKcF5UAWdDRaPpZUFWaHi6WZ3Q.woff2"

[ -s assets/fonts/fraunces-600.woff2 ]  || { say "· Fraunces 600";      get assets/fonts/fraunces-600.woff2  "$FRAUNCES_WOFF2"; }
[ -s assets/fonts/spacemono-400.woff2 ] || { say "· Space Mono 400";    get assets/fonts/spacemono-400.woff2 "$MONO400_WOFF2"; }
[ -s assets/fonts/spacemono-700.woff2 ] || { say "· Space Mono 700";    get assets/fonts/spacemono-700.woff2 "$MONO700_WOFF2"; }
cp -f licenses/OFL-1.1.txt assets/fonts/OFL-1.1.txt

say ""
say "Assets ready. Next:  python3 build_trajectory.py --demo"
