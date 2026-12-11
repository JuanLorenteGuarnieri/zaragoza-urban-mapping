# Real PNOA tile: 673-4613 (Aragón, NPC02)

This folder records the first real PNOA-LiDAR source tile supplied for the
Zaragoza Urban Mapping project. The original LAZ is intentionally not copied
into this repository/ZIP; it is 78 MB and should remain an immutable source
asset outside version control.

## Source file

- Filename: `PNOA_2023_ARA_673-4613_H30_NPC02.laz`
- Expected local path: `data/third_party/pnoa/PNOA_2023_ARA_673-4613_H30_NPC02.laz`
- Verify the original with `sha256sum -c data/processed/pnoa/zaragoza_673-4613/source_asset.sha256` from the repository root.
- Size: 78,829,482 bytes
- SHA-256: `773cf3a6f6781f7c08801e57eb1046c19a816f74f1ab44ef3689b095036b077b`
- PNOA product: third coverage (2022–2025), NPC02
- Filename survey year: 2023
- Horizontal CRS: EPSG:25830
- Vertical reference: orthometric heights, EGM2008-REDNAP according to the PNOA
  third-coverage classification specification. This vertical reference is
  external product metadata; the LAS WKT in this file is 2D horizontal only.

## Header-derived measurements

| Property | Value |
|---|---:|
| LAS version | 1.4 |
| Point format | 8 |
| Point record size | 38 bytes |
| Declared point count | 9,457,739 |
| Header-created date | 2025-07-04 |
| X bounds | 673000.000 – 673999.999 m |
| Y bounds | 4612000.000 – 4612999.999 m |
| Z bounds | 213.600 – 281.422 m |
| Mean density over XY header extent | 9.458 points/m² |

The mean density is `header point count / XY bounding-box area`. It is not a
local-density measurement and does not imply uniform coverage. The header has
LAS 1.4 extended return counters; these are recorded in `source_report.json`.
No classification histogram has been generated.

## Included products

- `source_report.json`: source provenance, interpreted horizontal CRS,
  return-count summary, extent, header date, and explicit decode status.
- `las_header_report.json`: detailed LAS header and VLR inspection.
- `tile_footprint.geojson`: tile boundary in longitude/latitude (OGC:CRS84).
- `subtiles_100m.geojson`: 10 × 10 management grid. Every cell is marked
  `extent_only_not_decoded`; it is not evidence that the cell contains points
  or a reconstructed surface.
- `tile_extent.png`: extent diagram only; **not a point-cloud rendering**.
- `checksums.sha256`: integrity hashes for the included audit products.
- `source_asset.sha256`: expected hash and repository-relative path for the original LAZ (the LAZ itself is not bundled).

## Current processing status

**Header inspected: yes. Point records decoded: no.**

The current execution environment has no `laspy`/`lazrs` decoder or PDAL
installation and could not reach the package index. Consequently, it has not
produced a real point-cloud preview, classification histogram, density raster,
or ground raster from this input.

On the workstation, install `requirements-lidar.txt`, place the original file
at the expected path, and run:

```bash
python -m pip install -r requirements-lidar.txt

python scripts/process_laz_tile.py inspect \
  data/third_party/pnoa/PNOA_2023_ARA_673-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_673-4613/audit_001

python scripts/process_laz_tile.py decode \
  data/third_party/pnoa/PNOA_2023_ARA_673-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_673-4613/decoded_001_001 \
  --chunk-size 500000 \
  --preview-points 250000 \
  --density-resolution 10 \
  --ground-resolution 0.5
```

The decode command creates a deterministic stream-stride PLY sample, class and
return histograms, a 10 m density GeoTIFF, and a 0.5 m raw ground-class raster.
The latter stores the minimum observed class-2 Z per cell with no interpolation
or gap filling; it is **not** an official PNOA MDT.

## Attribution

For derivative products, preserve the required source attribution. The CNIG
download pages specify the attribution form:

`Obra derivada de LiDAR-PNOA-cob3 2022-2025 CC-BY 4.0 scne.es`

See the links in `source_report.json` and [`docs/24-first-real-pnoa-tile.md`](../../../../docs/24-first-real-pnoa-tile.md).
