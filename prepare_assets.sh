#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
npm install --prefix "$tmp" --ignore-scripts --no-audit --no-fund --save-exact three@0.170.0 open-anatomy-3d@0.1.0
assets=app/src/main/assets
mkdir -p "$assets/vendor/three" "$assets/models"
cp -R "$tmp/node_modules/three/build" "$tmp/node_modules/three/examples" "$assets/vendor/three/"
cp "$tmp/node_modules/three/LICENSE" "$assets/vendor/three/"
for sex in male female; do cp "$tmp/node_modules/open-anatomy-3d/models/anatomy-$sex.glb" "$assets/models/"; done
test -s "$tmp/node_modules/open-anatomy-3d/models/LICENSE.txt"
cp "$tmp/node_modules/open-anatomy-3d/models/LICENSE.txt" "$assets/models/LICENSE.txt"
python3 validate_assets.py "$assets"
