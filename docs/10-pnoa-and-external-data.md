# 10 — PNOA and external data integration

## PNOA-LiDAR role

PNOA-LiDAR is a useful geographic and geometric starting reference for terrain,
buildings, vegetation and broad urban structure. The third national coverage is
specified at a minimum density of 5 points/m², but availability and publication
status of source and derived products must be checked for each area/tile. This
density does not imply uniform point spacing or complete facade coverage.

The airborne survey cannot be expected to provide detailed street-facing
windows, doors, balconies, shopfronts or surfaces hidden from above. The mobile
RGB capture is intended to complement, not replace, it.

## Data acquisition

Official entry points (verify current contents before each download):
- CNIG download centre, PNOA-LiDAR third coverage: https://centrodedescargas.cnig.es/CentroDescargas/lidar-tercera-cobertura
- PNOA-LiDAR technical specifications: https://pnoa.ign.es/pnoa-lidar/especificaciones-tecnicas
- PNOA-LiDAR downloadable products: https://pnoa.ign.es/pnoa-lidar/productos-a-descarga

Do not bundle downloaded PNOA files into this source repository. Store them in
`data/third_party/pnoa/` or an external data drive and maintain a local inventory
with source URL, download date, tile identifier, acquisition epoch, checksum,
CRS, vertical datum, classification and license metadata.

## Local inventory workflow

The inventory workflow is deliberately conservative: it records facts about
the files and preserves supplied provenance, but it does not guess the survey
epoch, CRS, vertical reference or license from a filename.

```bash
# 1. Put downloaded source files under this directory (or point --root to a drive).
mkdir -p data/third_party/pnoa

# 2. Scan LAS/LAZ files, compute SHA-256 and update the CSV inventory.
python scripts/pnoa_inventory.py \
  --root data/third_party/pnoa \
  --csv data/pnoa_inventory.csv \
  --no-pdal-info

# 3. Optionally add a PDAL metadata summary for each source file.
python scripts/pnoa_inventory.py \
  --root data/third_party/pnoa \
  --csv data/pnoa_inventory.csv \
  --metadata-dir data/derived/pnoa_metadata

# 4. Audit inventory completeness. Add --verify-hashes to recompute each digest.
python scripts/inspect_pnoa_inventory.py \
  --root data/third_party/pnoa \
  --csv data/pnoa_inventory.csv \
  --verify-hashes
```

The scanner is safe to rerun: stable asset IDs and user-entered provenance are
preserved, and generated scan notes are refreshed rather than accumulated. The
audit command does not change the inventory or the source files. It reports
missing files relative to the selected root, duplicate IDs/names, malformed
hashes and metadata gaps. Hash recomputation is opt-in because reading many
large LAZ files can take a long time. Rows belonging to another storage root
are retained and appear as missing when auditing a different root; that is not
a claim that the source asset has been deleted.

A separate header inspector can read LAS/LAZ public headers and VLR directories
without decoding point records; see
[`19-las-laz-header-inspection.md`](19-las-laz-header-inspection.md).

If PDAL is installed, the scanner runs `pdal info --summary` and saves the
returned metadata as a sidecar JSON keyed by the file digest. This summary is
for inspection only; it is not a substitute for validating coordinate systems,
vertical datums, class codes or survey metadata against the authoritative
product documentation.

## Product interpretation

- LAZ/LAS: point-cloud source; inspect point format, classification, CRS and metadata.
- MDT: terrain model (ground surface), not building roofs.
- MDS: surface model (may include buildings/vegetation depending on product definition and processing).
- Orthophoto: visual reference; check acquisition date, resolution and license.

Never infer the content of a product from its filename alone. Inspect metadata
and compare samples. A LAS/LAZ inventory is not yet a spatial coverage map:
that requires reliable tile footprints or bounds read from each file and
transformed into the project's chosen CRS.

## CRS and heights

For Zaragoza, EPSG:25830 is the expected horizontal working CRS for many
mainland Spain products, but every downloaded file must be checked. PNOA
elevation products commonly use orthometric heights. Preserve the source
vertical reference and use a documented vertical transformation when combining
with GNSS ellipsoidal heights. Unknown or absent vertical metadata must remain
unknown; do not silently assign a vertical datum.

## License and attribution

Check the specific dataset's metadata and license before redistribution or
publication. For PNOA/CNIG products distributed under CC BY 4.0, comply with
attribution requirements and preserve source/author credit in derived product
metadata and any public-facing acknowledgements. Do not assume every third-party
dataset used alongside PNOA has the same license.

## Inventory template

`data/pnoa_inventory.csv` is the project inventory template. Each row represents
one source asset. Record a checksum and never modify original source files in
place. Keep original downloads immutable; all decimation, reprojection and
cleaning belong under `data/derived/`.
