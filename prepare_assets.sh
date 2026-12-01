#!/usr/bin/env bash
set -euxo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
npm install --prefix "$tmp" --ignore-scripts --no-audit --no-fund --save-exact three@0.170.0 open-anatomy-3d@0.1.0
assets=app/src/main/assets
mkdir -p "$assets/vendor/three" "$assets/models"
cp -R "$tmp/node_modules/three/build" "$tmp/node_modules/three/examples" "$assets/vendor/three/"
cp "$tmp/node_modules/three/LICENSE" "$assets/vendor/three/"
for sex in male female; do cp "$tmp/node_modules/open-anatomy-3d/models/anatomy-$sex.glb" "$assets/models/"; done
pkg="$tmp/node_modules/open-anatomy-3d"
test -s "$pkg/LICENSE-MODELS.md"
cp "$pkg/LICENSE-MODELS.md" "$assets/models/LICENSE.txt"
cp "$pkg/ATTRIBUTION.md" "$pkg/LICENSE" "$assets/models/"
python3 validate_assets.py "$assets"
