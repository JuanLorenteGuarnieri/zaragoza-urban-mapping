# Zaragoza Urban Mapping

**Offline-first urban capture and reconstruction — development release 0.5.1**

This repository is an engineering project for progressively building a metric,
3D, game-oriented model of Zaragoza from pedestrian mobile captures, anchored
to official geospatial references such as PNOA-LiDAR where available.

> **Current state:** UCP lifecycle, PNOA inventory/audit and versioned map-release
packaging run on the workstation; core C++ tile indexing and keyframe scoring
are implemented and tested. Android contains a device-profile probe, UCP writer
and raw IMU recorder, but has not yet been built or validated on the target
phone. Camera capture, GNSS, VIO/SLAM, georeferencing, photogrammetry, PNOA
point-cloud processing against real source tiles, metric georeferencing, and map fusion remain under development.

## System goals

1. Capture RGB imagery, IMU and GNSS observations on Android without requiring network access.
2. Store a portable **Urban Capture Package (UCP)** with explicit sensor, clock, CRS and integrity metadata.
3. Transfer complete sessions manually to a Windows/Linux workstation.
4. Reprocess visual-inertial trajectory estimates, register them to the geographic reference and reconstruct street-level geometry.
5. Keep original PNOA, mobile reconstruction and fused products separate and provenance-aware.
6. Export incremental map packages to the phone and game-oriented assets (meshes, textures, LODs and collision geometry).

## Implemented vertical slice

### Workstation: UCP tools

```bash
# Create a local test/import session.
python scripts/urban_mapper.py create-session data/raw/walk_001 \
  --manufacturer vivo --model "Vivo Y33s"

# Add an image with its actual capture metadata (the timestamp below is only a placeholder).
python scripts/urban_mapper.py append-frame data/raw/walk_001 ./frame_0001.jpg \
  --timestamp-ns 123456789 --clock-domain python_time.monotonic_ns \
  --width 4000 --height 3000 --kind keyframe --camera-id 0

# Inspect, validate and close.
python scripts/urban_mapper.py inspect-session data/raw/walk_001
python scripts/urban_mapper.py validate-session data/raw/walk_001
python scripts/urban_mapper.py finalize-session data/raw/walk_001
```

The CLI refuses to close an empty session. It verifies frame hashes and
monotonic timestamps, rejects path traversal and symlinks, and checks that the
package checksum inventory covers every regular file. Read
[`docs/16-ucp-tooling.md`](docs/16-ucp-tooling.md) before importing device data:
workstation and phone monotonic clocks are different domains and must never be
mixed.

### PNOA source inventory

After downloading source LAS/LAZ files into `data/third_party/pnoa/`, scan and
record their SHA-256 digests. The optional PDAL pass stores a metadata summary
without guessing missing CRS or height-datum information:

```bash
python scripts/pnoa_inventory.py --root data/third_party/pnoa --no-pdal-info
python scripts/inspect_pnoa_inventory.py --root data/third_party/pnoa --verify-hashes
```

The scanner preserves user-entered provenance; the auditor reports incomplete
metadata, duplicate asset IDs and missing/changed files. Inspect a LAS/LAZ public
header and VLR directory without decoding point records:

```bash
python scripts/inspect_las_header.py data/third_party/pnoa/example.laz
# or: python scripts/urban_mapper.py inspect-las <file.laz>
```

The header tool parses the 2111/2112 WKT VLR record roles correctly and reads
LAS 1.4 extended point counts by return. It does not decode LAZ chunks or claim
to validate point coordinates. See
[`docs/19-las-laz-header-inspection.md`](docs/19-las-laz-header-inspection.md).

### First real PNOA tile: Zaragoza 673-4613 (new)

A real user-supplied LAZ tile has now been audited:

- 9,457,739 declared points, LAS 1.4 point format 8.
- Horizontal CRS EPSG:25830, extent approximately 1 × 1 km.
- Header-derived mean density 9.458 points/m².
- 3 VLRs, including OGC Coordinate System WKT record 2112.
- A 100-cell 100 m management grid and RFC 7946 footprint are generated.
- Vertical reference is recorded from the external IGN PNOA specification
  (orthometric, EGM2008-REDNAP), not inferred from the 2D WKT.

The raw 78 MB LAZ is not included in the repository. Copy it to
`data/third_party/pnoa/` and run the header-only audit:

```bash
python scripts/process_laz_tile.py inspect \
  data/third_party/pnoa/PNOA_2023_ARA_673-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_673-4613/audit_001
```

For full point-record analysis, install the optional dependencies and run the
chunked decoder:

```bash
python -m pip install -r requirements-lidar.txt
python scripts/process_laz_tile.py decode \
  data/third_party/pnoa/PNOA_2023_ARA_673-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_673-4613/decoded_001 \
  --chunk-size 500000 --preview-points 250000 \
  --density-resolution 10 --ground-resolution 0.5
```

It is designed to output a sampled RGB PLY, actual class/return histograms,
10 m point-density GeoTIFF and 0.5 m raw ground-class raster (no interpolation).
**The real LAZ point stream has not yet been decoded in this sandbox** because
the lazrs/PDAL decoder dependencies could not be installed here. Therefore no
real classification counts, density raster, ground raster or 3D cloud preview
are included yet. The included PNG is only a diagram of the file extent.

#### Windows 11 / PowerShell setup

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt -r requirements-lidar.txt

# Copy the original LAZ into data\third_party\pnoa first.
$actual = (Get-FileHash .\data\third_party\pnoa\PNOA_2023_ARA_673-4613_H30_NPC02.laz -Algorithm SHA256).Hash.ToLower()
$expected = "773cf3a6f6781f7c08801e57eb1046c19a816f74f1ab44ef3689b095036b077b"
if ($actual -ne $expected) { throw "LAZ SHA-256 does not match the audited source file" }

python scripts\process_laz_tile.py decode `
  data\third_party\pnoa\PNOA_2023_ARA_673-4613_H30_NPC02.laz `
  data\processed\pnoa\zaragoza_673-4613\decoded_001 `
  --chunk-size 500000 --preview-points 250000 `
  --density-resolution 10 --ground-resolution 0.5
```

Read [`docs/24-first-real-pnoa-tile.md`](docs/24-first-real-pnoa-tile.md).

### C++ core tools

```bash
cmake -S . -B build -DURBAN_BUILD_TESTS=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
ctest --test-dir build --output-on-failure

# Example: find a tile using an explicit EPSG:25830 grid.
./build/urban_mapper_cpp tile-id 25830 500000 4600000 100 500115 4600090 0

# Evaluate an example keyframe candidate (scores are experimental).
./build/urban_mapper_cpp keyframe-score 0.8 14 0.75 0.9 0.9 0.95 0.8

# Optional PROJ-backed transform; z is passed through because both vertical labels match.
./build/urban_mapper_cpp coord-transform EPSG:4326 EPSG:25830 unknown -0.8891 41.6488 250
```

`TileSchemeIndex` defines exact boundary and level semantics. `KeyframePolicy`
separates hard image/tracking rejection from the weighted candidate score.
The optional PROJ-backed `CoordinateTransformer` implements explicit CRS
operations and refuses silent vertical-datum changes. Install PROJ's development
package before CMake configuration to enable it. Neither the default keyframe
thresholds nor the example score have been validated against real reconstruction
results.

### PNOA processing with PDAL (new)

Three workstation pipelines are now implemented: voxel-decimated XYZ PLY previews,
ground-class GeoTIFF rasterization, and XY LAZ splitting. They can be planned
without PDAL and executed when the external PDAL CLI is installed:

```bash
python scripts/process_pnoa.py preview data/third_party/pnoa/source.laz \
  data/derived/pnoa/preview.ply --voxel-size 0.5 --dry-run
python scripts/process_pnoa.py ground-dem data/third_party/pnoa/source.laz \
  data/derived/pnoa/ground-mdt.tif --resolution 0.5
python scripts/process_pnoa.py split data/third_party/pnoa/source.laz \
  'data/derived/pnoa/tiles/tile_#.laz' --tile-size 100 \
  --origin-x 500000 --origin-y 4600000
```

These operations do not guess the source CRS or vertical datum. Reprojection
is opt-in and requires explicit source SRS and target EPSG. See
[`docs/20-pnoa-processing.md`](docs/20-pnoa-processing.md).

### COLMAP and game-asset workflow (new)

The workstation now has a COLMAP CLI orchestrator for sparse SfM and optional
dense MVS/Poisson meshing. It accepts any prepared image directory, so it can
be exercised independently of Android capture:

```bash
python scripts/run_colmap.py data/imported/images data/derived/colmap/test --dry-run
python scripts/run_colmap.py data/imported/images data/derived/colmap/test --dense
```

A Blender background script can create basic mesh LODs, a collision proxy and
a GLB from an existing mesh. It does not perform retopology or texture baking;
see [`docs/21-colmap-workflow.md`](docs/21-colmap-workflow.md) and
[`docs/22-game-asset-preparation.md`](docs/22-game-asset-preparation.md).

### Versioned map release packaging

The Python CLI can create a release, add prepared tile assets, finalize a
checksummed package and validate it before transfer. For example:

```bash
python scripts/urban_mapper.py create-map-release data/releases/zaragoza_0_1 \
  --project-id 4e4b7f1e-df1f-48ec-96af-7b6dcf23a882 --version 0.1.0-dev.1 \
  --horizontal-epsg 25830 --vertical-datum unknown
python scripts/urban_mapper.py add-map-tile data/releases/zaragoza_0_1 data/derived/tile_001.glb \
  --tile-id L0_X0_Y0 --layers mesh,building_context
python scripts/urban_mapper.py finalize-map-release data/releases/zaragoza_0_1
python scripts/urban_mapper.py validate-map-release data/releases/zaragoza_0_1
```

The publisher packages already-generated assets; it does not produce the tile
geometry, transform coordinate systems or infer a vertical datum. Finalized
releases are immutable through this CLI. Read [`docs/18-map-release-packages.md`](docs/18-map-release-packages.md).

### Incremental map updates (new)

The workstation can now compare two finalized releases and produce a checksummed
delta containing only added/replaced tile assets plus deletion records. It can
validate the delta and apply it into a new directory using a staging-and-rename
transaction:

```bash
python scripts/map_delta.py create data/releases/v1 data/releases/v2 data/exports/v1-v2.delta
python scripts/map_delta.py validate data/exports/v1-v2.delta
python scripts/map_delta.py apply data/releases/v1 data/exports/v1-v2.delta data/releases/installed-v2
```

See [`docs/23-incremental-map-updates.md`](docs/23-incremental-map-updates.md).
The Android-side installer and rollback UI remain pending device integration.

### Android: device profile and capture primitives

Open `apps/android/urban-capture/` in Android Studio. The current launch screen
collects Camera2 and sensor capabilities and can export `device_profile.json`.
The project also contains a UCP writer, an accelerometer/gyroscope recorder,
a testable capture-session state machine and a keyframe-scoring policy. The
state machine is not yet wired to Camera2, and the scoring policy still needs
real image-derived metrics. The manual Camera2 capture UI and GNSS logger are
not yet wired into the app.

The Android project requires Android Studio, Android SDK 35 and a compatible
Gradle/Android Gradle Plugin installation. No Gradle wrapper is included.
The Android source has not yet been compiled in this development environment;
first build and run the capability probe on the Vivo Y33s, then inspect the
exported report before choosing image dimensions or assuming sensor rates.

## Repository map

```text
apps/android/urban-capture/     Android device probe and capture components
apps/desktop/urban-mapper/       C++ workstation diagnostics
python/urban_mapping/            Python UCP, LAS/LAZ inspection, PNOA and map-release tools
libs/urban_core/                 Shared C++ domain and geometry algorithms
schemas/                         Versioned JSON Schema contracts
examples/                        Clearly synthetic UCP examples
config/                           Starter capture/mapper profiles
data/                             Inventory templates; no PNOA data included
docs/                             Architecture, formats, pipeline, QA and ADRs
scripts/                          UCP, LAS/LAZ, PNOA, COLMAP, deltas and asset tools
tests/                            C++ and Python unit tests
```

## Validation and tests

Install the development dependency and run the test suites:

```bash
python -m pip install -r requirements-dev.txt
python scripts/validate_project.py
python -m unittest discover -s tests/python -v
```

The CI workflow runs these checks alongside the C++ build and CTest suite.

## Data, accuracy and licensing constraints

- No PNOA point clouds, orthophotos, map tiles or street imagery are bundled.
- PNOA coverage and derived-product availability vary by tile; inspect each acquisition/product before planning the pipeline.
- Airborne LiDAR is useful for terrain/building context but does not provide complete street-facing facades.
- Phone GNSS and monocular visual-inertial estimates are not treated as survey-grade ground truth; independent checkpoints are required.
- Unknown vertical datums block height fusion. In particular, do not mix ellipsoidal GNSS heights with orthometric PNOA heights without a documented transformation.
- No software license has been selected for this repository. External dataset terms and attribution must be preserved independently; see [`docs/10-pnoa-and-external-data.md`](docs/10-pnoa-and-external-data.md).

## Recommended next development milestone

Complete and validate a manual Camera2 capture workflow on the Vivo Y33s that
writes image frames and IMU samples into a closed UCP, then add a GNSS stream
and a repeatable calibration procedure. Only after this on-device data contract
is proven should the project integrate VIO/SLAM and photogrammetry dependencies.
