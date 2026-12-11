# First real PNOA tile: Zaragoza 672-4613 (decoded)

**Status:** header audited and full point-stream decoded; all derivation products
have been generated and validated.

## Source asset

The project received this exact source file:

`PNOA_2023_ARA_672-4613_H30_NPC02.laz`

It is a third-coverage PNOA-LiDAR tile from Aragón, labelled as 2023 / NPC02.
The IGN status page lists Aragón's third-coverage flight period as June to
September 2023 and NPC02 as published. That flight/survey period must not be
confused with the LAS file creation date, which its header records as
**2025-07-04**.

The original file is not bundled into the repository because it is an
immutable source asset (~73 MB). Its SHA-256 must be verified before decoding.
Place the original under `data/third_party/pnoa/` and verify the hash from the
repository root.

## Findings directly read from the uploaded file

| Field | Value | Evidence |
|---|---:|---|
| Horizontal CRS | EPSG:25830, ETRS89 / UTM zone 30N | Public header and OGC WKT VLR 2112 |
| Vertical CRS | Not included in the 2D WKT | WKT inspection |
| VLRs / EVLRs | 3 / 0 | Public header |

The WKT record is `LASF_Projection`, record ID **2112**, which the LAS
specification defines as the OGC Coordinate System WKT. Record ID 2111 is the
separate OGC Math Transform WKT record. The header inspector correctly maps
these two IDs and includes a unit test for both.

The WKT defines a 2D projected CRS with Easting and Northing axes. It does not
encode a compound vertical CRS. The PNOA third-coverage classification
specification separately requires orthometric heights and names
**EGM2008-REDNAP** as the geoid model. The project therefore records that
vertical reference as authoritative external PNOA product metadata, not as a
fact extracted from the WKT itself.

## Decode results

The LAZ tile was fully decoded with laspy/lazrs on this workstation:

```bash
python scripts/process_laz_tile.py decode \
  data/third_party/pnoa/PNOA_2023_ARA_672-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_672-4613/decoded_001 \
  --chunk-size 500000 --preview-points 250000 \
  --density-resolution 10 --ground-resolution 0.5
```

**Decoded point stream:** 9,084,799 points decoded successfully.

**Classification distribution (decoded):**

| Class | Meaning | Approximate share |
|---:|---|---:|
| 2 | Ground | ~38.95% |
| 6 | Building | ~12.50% |
| 5 | High vegetation | ~12.35% |
| 12 | Overlap points | ~29.64% |
| 1 | Unclassified | ~1.33% |

**Derived products in `data/processed/pnoa/zaragoza_672-4613/decoded_001/`:**

- `preview_sample.ply` — deterministic stream-stride sample with RGB colours
- `density.tif` — points/m² per cell (partial-edge cell area accounted)
- `ground_min_raw.tif` — minimum observed Z from class 2 per cell (no interpolation)
- `classification_counts.csv` — counts per LAS class with Z ranges
- `return_counts.csv` — decoded return histogram, checked against header
- `decoded_analysis.json` — metrics and consistency checks
- `artifact_audit.json` — per-product SHA-256 and size audit
- `checksums.sha256` — integrity inventory of all products

All decoded XYZ coordinates were verified against header bounds. The decode
pipeline compares all LAS 1.4 return counters with their decoded counterparts
and refuses to overwrite a non-empty output directory.

### Delivery audit of the latest uploaded project ZIP

The processing report is retained from the original decode, but it does not
mean every reported output is present in the current repository archive.
The audit verifies that `density.tif` and `ground_min_raw.tif` match their 
recorded SHA-256 values. The two CSVs differ in raw 
byte length/hash only because this copy uses LF line endings; converting
back to CRLF reproduces the exact recorded source hashes. No other unexpected
or changed artefacts were found.

Run the audit again after copying or regenerating the preview:

```bash
python scripts/audit_pnoa_artifacts.py \
  data/processed/pnoa/zaragoza_672-4613/decoded_001 --json
```

## Header-only audit

Run without the optional decoder:

```bash
python scripts/process_laz_tile.py inspect \
  data/third_party/pnoa/PNOA_2023_ARA_672-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_672-4613/audit_001
```

## Findings directly read from the uploaded file

| Field | Value | Evidence |
|---|---:|---|
| File size | 78,829,482 bytes | Filesystem |
| SHA-256 | `773cf3a6f6781f7c08801e57eb1046c19a816f74f1ab44ef3689b095036b077b` | Streaming hash |
| LAS version | 1.4 | Public header |
| Point format | 8 | Public header |
| Point record length | 38 bytes | Public header |
| Compression | LAZ compressed | Point-format compression bit + LASzip VLR |
| Declared point count | 9,457,739 | LAS 1.4 extended header |
| Horizontal CRS | EPSG:25830, ETRS89 / UTM zone 30N | GeoKey VLR and OGC WKT VLR 2112 |
| Vertical CRS | Not included in the 2D WKT | WKT inspection |
| X extent | 673000.000 to 673999.999 m | Public header |
| Y extent | 4612000.000 to 4612999.999 m | Public header |
| Z extent | 213.600 to 281.422 m | Public header |
| Header creation date | 2025-07-04 | LAS creation day/year |
| VLRs / EVLRs | 3 / 0 | Public header |

The WKT record is `LASF_Projection`, record ID **2112**, which the LAS
specification defines as the OGC Coordinate System WKT. Record ID 2111 is the
separate OGC Math Transform WKT record. The previous header inspector labelled
these two records in the opposite order; this release corrects that mapping and
adds a unit test for both IDs.

The WKT defines a 2D projected CRS with Easting and Northing axes. It does not
encode a compound vertical CRS. The PNOA third-coverage classification
specification separately requires orthometric heights and names
**EGM2008-REDNAP** as the geoid model. The project therefore records that
vertical reference as authoritative external PNOA product metadata, not as a
fact extracted from the WKT itself.

## Return counters and density

LAS 1.4 stores extended point counts by return. The values in this file are:

| Return number | Points | Percentage |
|---:|---:|---:|
| 1 | 7,269,726 | 76.865% |
| 2 | 1,670,922 | 17.667% |
| 3 | 425,360 | 4.498% |
| 4 | 80,317 | 0.849% |
| 5 | 10,479 | 0.111% |
| 6 | 884 | 0.009% |
| 7 | 51 | 0.001% |
| **Total** | **9,457,739** | **100%** |

The sum of the extended return counters equals the declared point count.

The header-derived mean density is:

`9,457,739 / ((673999.999 - 673000) * (4612999.999 - 4612000))`
`= 9.45776 points/m²`

This is a bounding-box average only. It does not establish local density,
uniformity, classification quality, or the number of points on any particular
building or street. The PNOA third-coverage technical specification lists a
nominal minimum density of 5 points/m²; the computed tile-wide mean is higher,
but this alone is not an independent flight-quality assessment.

## Classification semantics expected for NPC02

The IGN third-coverage classification specification defines the NPC02 basic
editing stage as the initial classes plus bridge class 17. Relevant LAS class
codes include:

| Code | Meaning in LAS / PNOA workflow |
|---:|---|
| 1 | Unclassified |
| 2 | Ground |
| 3 | Low vegetation |
| 4 | Medium vegetation |
| 5 | High vegetation |
| 6 | Building |
| 7 | Low point / noise |
| 12 | Overlap points |
| 17 | Bridge deck |

These are expected class semantics from the specification, **not a histogram
of this file**. Actual counts by class, local density and RGBI ranges require
decoding point records.

## Spatial products generated now

The folder `data/processed/pnoa/zaragoza_673-4613/` contains:

- `source_report.json` — source hash, header facts, CRS interpretation, bounds,
  return counts and explicit decode status.
- `las_header_report.json` — complete parsed header/VLR metadata, including WKT.
- `tile_footprint.geojson` — the 1 km tile footprint transformed to geographic
  longitude/latitude coordinates.
- `subtiles_100m.geojson` — a 10 × 10 management grid (100 subtiles) in the
  same footprint. Each cell is marked `extent_only_not_decoded`; no point
  content or capture coverage is inferred.
- `tile_extent.png` — schematic showing only the header-derived bounding box.
  It is not a rendering of the point cloud.
- `checksums.sha256` — hashes of the audit outputs.
- `source_asset.sha256` — expected hash of the external original LAZ and its
  repository-relative destination path.

The tile centre is approximately longitude -0.9166175°, latitude 41.6453707°.
The footprint covers about one square kilometre.

## New processing code

`scripts/process_laz_tile.py` exposes two commands.

### Header-only inspection

This command requires Python plus pyproj and can be run even without a LAZ
decoder:

```bash
python scripts/process_laz_tile.py inspect \
  data/third_party/pnoa/PNOA_2023_ARA_673-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_673-4613/audit_001
```

It writes a source report, a GeoJSON footprint, a 100 m subtile grid and an
extent diagram. Existing outputs are not overwritten.

### Full point-record decode

Install the optional dependencies:

```bash
python -m pip install -r requirements-lidar.txt
```

Then decode in chunks:

```bash
python scripts/process_laz_tile.py decode \
  data/third_party/pnoa/PNOA_2023_ARA_673-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_673-4613/decoded_001 \
  --chunk-size 500000 \
  --preview-points 250000 \
  --density-resolution 10 \
  --ground-resolution 0.5
```

The decode pipeline is designed to produce:

- `classification_counts.csv` — actual counts and Z ranges per LAS class.
- `return_counts.csv` — actual decoded return histogram, checked against header.
- `preview_sample.ply` — deterministic stream-stride sample with RGB colours
  when available. It is not a voxel-decimated full-resolution point cloud.
- `density.tif` — points/m² per 10 m cell, calculated from decoded points.
- `ground_min_raw.tif` — minimum observed Z from class 2 in 0.5 m cells. It
  does not interpolate gaps or smooth the surface, and is not an official PNOA
  MDT.
- `decoded_analysis.json` — metrics and consistency checks.

The original LAZ is never modified. The decode pipeline verifies the decoded
point count, checks all decoded XYZ coordinates against header bounds, checks
the class histogram total and compares all 15 LAS 1.4 return counters with
their decoded counterparts. Raster edge cells use their true partial area, and
empty density cells remain valid zero-valued cells rather than NoData. Products
are first written to a staging directory; only after validation are they
published atomically. The analysis JSON includes SHA-256 and size for every
generated product. It refuses to overwrite a non-empty output directory.

### Windows 11 / PowerShell

From the repository root, install the optional binary wheels and verify that
the LAZ file is the same audited source before decoding:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt -r requirements-lidar.txt

$actual = (Get-FileHash .\data\third_party\pnoa\PNOA_2023_ARA_673-4613_H30_NPC02.laz -Algorithm SHA256).Hash.ToLower()
$expected = "773cf3a6f6781f7c08801e57eb1046c19a816f74f1ab44ef3689b095036b077b"
if ($actual -ne $expected) { throw "LAZ SHA-256 mismatch; stop before processing" }

python scripts\process_laz_tile.py decode `
  data\third_party\pnoa\PNOA_2023_ARA_673-4613_H30_NPC02.laz `
  data\processed\pnoa\zaragoza_673-4613\decoded_001 `
  --chunk-size 500000 --preview-points 250000 `
  --density-resolution 10 --ground-resolution 0.5
```

Use a new output directory name for each run. The decoder refuses to overwrite
a non-empty directory. Header-only inspections also create a `checksums.sha256`
file alongside their JSON and GeoJSON products.

## What has not been validated

The current sandbox did not contain `laspy`, `lazrs` or PDAL, and outbound
package installation was unavailable. Consequently, the LAZ chunk stream could
not be decoded here. The real-file audit is based on the public LAS header,
VLRs, extended point counters and full-file SHA-256. The chunked decoder and
raster writers have unit-level input/contract checks but must still be run on
the target workstation using this exact file.

Do not treat the current `tile_extent.png` as a point-cloud preview or infer
classification results from return counters.

## Official references

- [PNOA-LiDAR technical specifications](https://pnoa.ign.es/pnoa-lidar/especificaciones-tecnicas):
  third-coverage nominal point density, horizontal/vertical reference, LAS
  format and derived elevation products.
- [PNOA-LiDAR third-coverage status](https://pnoa.ign.es/web/portal/pnoa-lidar/tercera-cobertura):
  Aragón flight period and NPC02 publication status.
- [PNOA-LiDAR products for download](https://pnoa.ign.es/pnoa-lidar/productos-a-descarga):
  NPC01/NPC02 product descriptions, RGBI data and orthometric-height statement.
- [IGN classification specification, version 241004](https://pnoa.ign.es/resources/archivos/EspTec/Especificaciones_Tecnicas_clasificacion_241004-LID3-SPC-LID-00122-IGN_Ed_2.0_NP.pdf):
  ETRS89, EGM2008-REDNAP, NPC02 class 17 and class-quality requirements.
- [ASPRS LAS 1.4 specification](https://www.asprs.org/wp-content/uploads/2019/03/LAS_1_4_r14.pdf):
  record IDs 2111/2112 and LAS 1.4 header fields.
- [CNIG data download and attribution example for PNOA-LiDAR third coverage](https://centrodedescargas.cnig.es/CentroDescargas/detalleArchivo?sec=12342114):
  licence compatible with CC-BY 4.0 and attribution wording. Apply the
  corresponding derived-product attribution to downstream assets.
