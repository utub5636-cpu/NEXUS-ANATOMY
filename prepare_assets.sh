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

# Full-resolution regional anatomy, fetched selectively through Git LFS.
GIT_LFS_SKIP_SMUDGE=1 git clone --depth 1 https://github.com/olivercase/body_parts_3d_api.git "$tmp/bp3d"
python3 "$tmp/bp3d/bp3d_subset.py" --group leg_muscle --group spine --download --out "$tmp/regions"
python3 -m pip install --quiet trimesh==4.6.8 numpy==2.2.6
python3 - "$tmp/regions" "$assets/models" <<'PY'
import sys, pathlib, trimesh, numpy as np
src,dst=map(pathlib.Path,sys.argv[1:])
for group,kind in [('leg_muscle','muscle'),('spine','bone')]:
    scene=trimesh.Scene()
    files=sorted((src/group).glob('*.obj'))
    assert len(files)>=20, (group,len(files))
    for p in files:
        mesh=trimesh.load(p,force='mesh',process=True)
        assert len(mesh.faces)>0
        mesh.apply_transform(trimesh.transformations.rotation_matrix(-np.pi/2,[1,0,0]))
        name=kind+' '+p.stem
        scene.add_geometry(mesh,node_name=name,geom_name=name)
    scene.export(dst/(group+'.glb'))
    print(group,len(files),sum(len(m.faces) for m in scene.geometry.values()))
PY
printf '%s\\n' 'BodyParts3D, © The Database Center for Life Science, CC BY-SA 2.1 Japan (historical dataset license).' 'https://creativecommons.org/licenses/by-sa/2.1/jp/' 'Source: https://github.com/olivercase/body_parts_3d_api' 'Modified: OBJ to GLB, orientation adjustment.' > "$assets/models/BODYParts3D-LICENSE.txt"
