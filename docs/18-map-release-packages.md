# 18 — UrbanMap release package tooling

## Scope

The release packager turns tile assets that already exist into a versioned,
transportable directory. It does not create terrain, inspect LAS/LAZ contents,
reproject assets, generate meshes or decide which source wins during fusion.
Those operations remain upstream responsibilities.

## Package layout

```text
release_0_1/
  map_manifest.json
  checksums.sha256
  tiles/
    L0_X0_Y0.glb
    L0_X0_Y1.ply
```

The manifest declares project/release UUIDs, semantic release label, horizontal
EPSG, explicit vertical datum string, tile-grid origin and size, tile IDs,
relative paths, layers, SHA-256 hashes and minimum reader version. The package
checksum file covers the manifest and every tile asset; it does not checksum
itself. The package can therefore be copied to removable storage and validated
without a network service.

## CLI workflow

```bash
python scripts/urban_mapper.py create-map-release data/releases/zaragoza_0_1 \
  --project-id 4e4b7f1e-df1f-48ec-96af-7b6dcf23a882 \
  --version 0.1.0-dev.1 \
  --horizontal-epsg 25830 \
  --vertical-datum unknown \
  --tile-size-m 100 \
  --origin-easting-m 500000 \
  --origin-northing-m 4600000

python scripts/urban_mapper.py add-map-tile data/releases/zaragoza_0_1 \
  data/derived/tile_001.glb --tile-id L0_X0_Y0 --layers mesh,building_context

python scripts/urban_mapper.py finalize-map-release data/releases/zaragoza_0_1
python scripts/urban_mapper.py validate-map-release data/releases/zaragoza_0_1
```

Tile IDs are deliberately constrained to simple filename-safe characters. A
release rejects duplicate tile IDs, path traversal, symlink assets, conflicting
filenames and writes after finalization. To change a finalized package, create a
new release version instead of modifying the published directory.

## Validation model

Validation checks the manifest version and required metadata, tile ID/path
uniqueness, referenced-file existence, per-tile hashes, package-level hashes,
symlinks and unlisted/unreferenced files. The schema validator in CI separately
checks the Draft 2020-12 JSON contract. Consumers should validate the complete
package before importing any tile.

## Important constraints

- `vertical_datum: "unknown"` is legal for an experimental package, but such a
  package must not be used for metric height fusion until the datum is resolved.
- `horizontal_epsg` describes the tile coordinates; it does not transform them.
- `layers` are descriptive labels, not a standardized layer encoding yet.
- This is a full package format, not a delta/update format. Incremental updates,
  tombstones, rollback and atomic installation on Android remain future work.
- A GLB file can be packaged, but mesh quality, texture compression, LODs and
  collision simplification are not performed by this module.
