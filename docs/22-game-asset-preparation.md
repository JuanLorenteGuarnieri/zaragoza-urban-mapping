# 22 — Preparing reconstructed meshes for game engines

`scripts/blender/prepare_game_asset.py` is a Blender background script for
turning an existing mesh into a basic GLB containing LOD variants and a coarse
collision proxy. It is downstream of meshing; it cannot convert an unmeshed
point cloud into a watertight building automatically.

```bash
blender --background --python scripts/blender/prepare_game_asset.py -- \
  --input data/derived/colmap/run01/dense/meshed-poisson.ply \
  --output data/derived/game-assets/building_001.glb \
  --lod-ratios 0.5,0.2,0.05 --collision-ratio 0.02
```

The script imports PLY/OBJ/GLB, joins imported mesh objects, duplicates LOD0,
uses Blender's Decimate modifier for each requested ratio, creates a separate
coarse collision object and exports the selected objects as GLB. The ratios
are face-count simplification targets, not screen-space error guarantees.

Before shipping an asset:

- Inspect coordinate origin, units, axis orientation and transform scale.
- Remove reconstruction noise and floating components.
- Retopologize or remesh where decimation produces poor topology.
- Create UVs and bake/author materials; this script does not bake textures.
- Check collision proxy suitability and simplify it further if needed.
- Test GLB import, material appearance, LOD transitions and collision behavior
  in the target game engine.

This script has not been run against the user's Blender installation or a real
Zaragoza reconstruction. Blender Python API compatibility should be checked
against the installed Blender version.
