# 20 — PNOA processing with PDAL

This module adds executable PDAL pipeline generation for three workstation
operations. It does not interpret missing CRS/vertical metadata or alter source
LAS/LAZ files. All outputs belong under `data/derived/`.

## Requirements

- PDAL CLI available as `pdal` on PATH.
- A valid LAS/LAZ source and its CRS/vertical metadata independently checked.
- Sufficient free disk space for intermediate and output files.

The repository intentionally does not pin a PDAL binary: installation differs
between Windows, Linux and Conda. Verify `pdal --version` and run the dry-run
commands before processing.

## 1. XYZ preview

```bash
python scripts/process_pnoa.py preview \
  data/third_party/pnoa/source.laz data/derived/pnoa/preview.ply \
  --voxel-size 0.5 --dry-run

python scripts/process_pnoa.py preview \
  data/third_party/pnoa/source.laz data/derived/pnoa/preview.ply \
  --voxel-size 0.5 --log data/derived/pnoa/preview-pdal.log
```

The preview applies a voxel-centre nearest-neighbour filter and exports XYZ
only. A 0.5 m voxel is a starting point for visualization, not a claim that the
result has 4 points/m² or a guaranteed geometric error. For large areas, crop
first with `--bounds xmin ymin zmin xmax ymax zmax` in the current pipeline
coordinate system. Avoid reprojection unless the source SRS is known; if
needed, pass both `--source-srs` and `--target-epsg` explicitly.

## 2. Ground DEM

```bash
python scripts/process_pnoa.py ground-dem \
  data/third_party/pnoa/source.laz data/derived/pnoa/ground-mdt.tif \
  --ground-class 2 --resolution 0.5
```

The default selects LAS classification 2 (ground) and rasterizes the minimum
Z per cell. Verify the source classification scheme before using it. This
simple rasterization is not a production terrain interpolation method: empty
cells remain NoData and require a separately designed interpolation/void-fill
policy. It is not a substitute for an official MDT product when one is
available and suitable.

## 3. Management LAZ tiles

```bash
python scripts/process_pnoa.py split \
  data/third_party/pnoa/source.laz 'data/derived/pnoa/tiles/tile_#.laz' \
  --tile-size 100 --origin-x 500000 --origin-y 4600000
```

The splitter uses the supplied XY grid origin and cell size. It writes indexed
views; inspect every output's bounds and assign stable project tile IDs from
those bounds. This is a management split, not the final multi-LOD mobile tile
format. If the source CRS is not the project CRS, specify a verified source SRS
and target EPSG before splitting.

## Safety and provenance

- The source path must be a regular LAS/LAZ file, not a symlink.
- Output files are never overwritten by the pipeline planner.
- Reprojection is opt-in and explicit; the tool never assumes EPSG:25830.
- A horizontal reprojection does not transform a vertical datum by itself.
- Preserve the original file, inventory row, SHA-256, source URL, epoch and
  license. Store the generated PDAL log with derived outputs.
- Validate PDAL output with `pdal info --summary`, `inspect_las_header.py`,
  and an independent GIS viewer before using it for registration.

## Limitations

The PDAL orchestration commands are separate from the real-tile inspector and
optional chunked decoder in `scripts/process_laz_tile.py`. The latter uses
`laspy`/`lazrs` and is documented in
[`docs/24-first-real-pnoa-tile.md`](24-first-real-pnoa-tile.md). The tile
`PNOA_2023_ARA_672-4613_H30_NPC02.laz` has been fully decoded on this
workstation; products are in
`data/processed/pnoa/zaragoza_672-4613/decoded_001/`.

These tools do not generate classified building meshes, infer building
footprints, create phone-ready LOD packages, or perform vertical datum
conversion. The PDAL command pipeline is tested at planning level but has not
been executed against the supplied tile through the PDAL path (the laspy/lazrs
path was used instead).
