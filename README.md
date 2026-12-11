# Zaragoza Urban Mapping

**Offline-first urban capture and reconstruction — development release 0.8.0**

This repository is an engineering project for progressively building a metric,
3D, game-oriented model of Zaragoza from pedestrian mobile captures, anchored
to official geospatial references such as PNOA-LiDAR where available.

> **Current state (0.8.0-dev):** UrbanCapture now requests explicit IMU sampling
> periods (at most a 200 Hz target), declares `HIGH_SAMPLING_RATE_SENSORS`,
> records measured sensor cadence, and attempts a low-resolution 10 FPS Camera2
> YUV tracking-image stream alongside manual full-resolution JPEG keyframes.
> Tracking is a raw image stream only: it is not optical flow, automatic
> keyframe selection or VIO. Export is blocked while capture is active and
> verifies the complete SHA-256 inventory before ZIP creation. The workstation
> diagnoses tracking frames, calibration and session quality, calibrates camera
> intrinsics from checkerboard images, and prepares UCP keyframes for COLMAP.
> The supplied Vivo V2109 rear Camera2 timestamp source is `unknown`; image-only
> SfM is permitted, but camera/IMU temporal fusion remains blocked. The Android
> source has not been rebuilt into an APK in this environment because no Android
> SDK is configured; a new device regression is required after installing v0.8.0.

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
  --manufacturer vivo --model "Vivo V2109"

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

### First real PNOA tile: Zaragoza 672-4613 (decoded)

A real user-supplied PNOA LAZ tile has been fully audited and decoded:

- File: `PNOA_2023_ARA_672-4613_H30_NPC02.laz` (~73 MB)
- Horizontal CRS: EPSG:25830; extent approximately 1 × 1 km
- Header-derived mean density: ~9.08 points/m²
- 3 VLRs, including OGC Coordinate System WKT record 2112
- Classification distribution (decoded): Ground ~38.95%, Building ~12.50%,
  High vegetation ~12.35%, Overlap ~29.64%, Unclassified ~1.33%
- Delivered products in `data/processed/pnoa/zaragoza_672-4613/decoded_001/`:
  `density.tif`, `ground_min_raw.tif`, `classification_counts.csv`,
  `return_counts.csv`, `decoded_analysis.json`, `artifact_audit.json` and
  `checksums.sha256`

The source point stream was decoded successfully with laspy/lazrs. The original
decode report records a 245,535-point RGB `preview_sample.ply`, but that PLY is
missing from the latest uploaded repository ZIP. The audit verifies the TIFF
hashes and confirms both CSVs are byte-equivalent after restoring their
original CRLF line endings; it leaves the missing PLY as an explicit warning.
The original LAZ is not included here, so the preview must be regenerated from
the LAZ rather than fabricated. Re-run the artifact audit with:

```bash
python scripts/audit_pnoa_artifacts.py \
  data/processed/pnoa/zaragoza_672-4613/decoded_001 --json
```

The original tile was decoded with laspy/lazrs on the workstation:

```bash
python scripts/process_laz_tile.py decode \
  data/third_party/pnoa/PNOA_2023_ARA_672-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_672-4613/decoded_001 \
  --chunk-size 500000 --preview-points 250000 \
  --density-resolution 10 --ground-resolution 0.5
```

Header-only audit can be run without the optional decoder:

```bash
python scripts/process_laz_tile.py inspect \
  data/third_party/pnoa/PNOA_2023_ARA_672-4613_H30_NPC02.laz \
  data/processed/pnoa/zaragoza_672-4613/audit_001
```

The raw 73 MB LAZ is not included in the repository. Copy it to
`data/third_party/pnoa/` and verify its SHA-256 before decoding.

#### Windows 11 / PowerShell setup

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt -r requirements-lidar.txt

# Copy the original LAZ into data\third_party\pnoa first.
$actual = (Get-FileHash .\data\third_party\pnoa\PNOA_2023_ARA_672-4613_H30_NPC02.laz -Algorithm SHA256).Hash.ToLower()
$expected = "2cddbae98997307899ad4a148484e7a924d2c4dc9a24de4aca8782dc28a2c68c"
if ($actual -ne $expected) { throw "LAZ SHA-256 does not match the audited source file" }

python scripts\process_laz_tile.py decode `
  data\third_party\pnoa\PNOA_2023_ARA_672-4613_H30_NPC02.laz `
  data\processed\pnoa\zaragoza_672-4613\decoded_001 `
  --chunk-size 500000 --preview-points 250000 `
  --density-resolution 10 --ground-resolution 0.5
```

Read [`docs/24-first-real-pnoa-tile.md`](docs/24-first-real-pnoa-tile.md).

### C++ core tools

```bash
# Native generator (Visual Studio, Make, etc.)
cmake -S . -B build -DURBAN_BUILD_TESTS=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
ctest --test-dir build --output-on-failure

# Ninja generator (Windows example)
cmake -S . -B build -G Ninja -DCMAKE_MAKE_PROGRAM=C:\Android\ninja\ninja.exe -DURBAN_BUILD_TESTS=ON
<path-to-ninja>\ninja.exe -C build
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

### v0.8.0: camera calibration and UCP → COLMAP

Import and diagnose an Android UCP archive, then prepare a sparse SfM workspace
from manual high-resolution keyframes. The UCP remains immutable:

```powershell
python scripts\urban_mapper.py import-session-zip `
  .\data\incoming\walk.zip .\data\raw\walk_001
python scripts\urban_mapper.py analyze-session `
  .\data\raw\walk_001 --output .\data\processed\walk_001_analysis.json
python scripts\urban_mapper.py colmap-from-session `
  .\data\raw\walk_001 .\data\processed\walk_001\colmap --dry-run
```

For measured intrinsics, capture checkerboard images using exactly the same
rear camera, resolution, crop/zoom and focus configuration as the mapping
photos; then run `scripts/calibrate_camera.py`. Install the optional
`requirements-calibration.txt`. The result is a separate calibration JSON and
must match both the image resolution and Camera2 camera ID in the UCP. Do not
use the Vivo device-profile focal/sensor values as a measured calibration.

```powershell
python scripts\calibrate_camera.py `
  .\calibration_inputs\vivo_back_4080x3060 `
  .\calibration_output\vivo_back_4080x3060.json `
  --camera-id 0 --columns 9 --rows 6 --square-size-mm 25 --minimum-views 10
python scripts\urban_mapper.py colmap-from-session `
  .\data\raw\walk_001 .\data\processed\walk_001\colmap `
  --calibration .\calibration_output\vivo_back_4080x3060.json --dry-run
```

Review `colmap_bridge_report.json` and `colmap_plan.json` before running without
`--dry-run`. Install the COLMAP executable separately. Sparse SfM produces
relative geometry with arbitrary scale; it is not georeferenced, and the Vivo
rear-camera `UNKNOWN` timestamp source still prevents direct camera/IMU fusion.
Dense PatchMatch additionally requires a CUDA-enabled COLMAP build. Read
[`docs/27-v0-8-capture-reliability-and-colmap.md`](docs/27-v0-8-capture-reliability-and-colmap.md).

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

### Android: UrbanCapture field recorder

Open `apps/android/urban-capture/` in Android Studio. The app performs a
foreground-only offline capture session:

- Camera2 rear-camera preview and manual full-resolution JPEG keyframes.
- Best-effort simultaneous 640×480-class YUV tracking output near 10 FPS,
  stored separately as compressed JPEGs. If the HAL rejects the three-output
  combination, manual JPEG keyframes remain available and the fallback reason
  is recorded in `tracking/tracking_status.json`.
- Calibrated and uncalibrated accelerometer/gyroscope samples with native
  `SensorEvent.timestamp`, explicit requested sampling period, observed rate,
  interval/gap statistics, axes, units, accuracy and available bias estimates.
- Optional GPS-provider fixes with both elapsed-realtime and UTC timestamps,
  reported uncertainty, accuracy, mock flag and an explicit altitude datum.
- UCP 0.2.0 session writing, SHA-256 integrity inventory, incomplete-session
  recovery, export locking and complete pre-export package verification.

The tracking stream contains images only; it is not a feature tracker, optical
flow engine, automatic keyframe selector or VIO/SLAM implementation. The Vivo
V2109 profile supplied for this project reports Camera2 timestamp source
`unknown`; frame exposure timestamps therefore cannot yet be compared directly
with IMU/GNSS elapsed-realtime timestamps. No timestamp alignment is inferred
from image callback arrival time.

The Android module uses compile SDK 35, min SDK 26 and Java/Kotlin 17. Build
from PowerShell with Gradle 8.13 and Android SDK 35 (no Android Studio
required):

```powershell
$env:ANDROID_HOME = "C:\Android\sdk"
cd apps\android\urban-capture
Set-Content local.properties "sdk.dir=C:/Android/sdk"
C:\Android\gradle-8.13\bin\gradle.bat assembleDebug --no-daemon
```

The APK is built at
`app\build\outputs\apk\debug\app-debug.apk`. Install on the Vivo V2109:

```powershell
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

The supplied Vivo V2109 device profile reports Camera2 timestamp source
`unknown`. Version 0.8.0 declares `HIGH_SAMPLING_RATE_SENSORS` and no longer
requests `SENSOR_DELAY_FASTEST`/0 µs. See the app README and device procedure if
the old error persists after rebuilding and reinstalling the APK.

Android device testing remains unverified outside the user's own device. The
Android SDK is not bundled; install compile SDK 35 and build-tools separately
if not already present.

### Workstation: import Android capture ZIP

Copy the exported ZIP to the workstation and import it directly. Extraction is
performed in a staging directory; path traversal, symlinks, duplicate paths,
encrypted entries, oversized archives and UCP validation errors are rejected.
The destination is published only after validation succeeds.

```powershell
python scripts\urban_mapper.py import-session-zip `
  .\data\incoming\session_20261211.zip `
  .\data\raw\session_20261211

python scripts\urban_mapper.py inspect-session .\data\raw\session_20261211
python scripts\urban_mapper.py validate-session .\data\raw\session_20261211
```

The import command accepts both Android's `<session-name>/...` ZIP layout and
flat UCP ZIPs. Recovered/incomplete UCP sessions can be imported for diagnosis,
but remain labelled `incomplete`; a successful ZIP import is not a substitute
for a successful field capture.

Run the new session analyser immediately after import:

```powershell
python scripts\urban_mapper.py analyze-session .\data\raw\session_20261211
python scripts\urban_mapper.py analyze-session .\data\raw\session_20261211 `
  --output .\data\processed\session_20261211_analysis.json

# Optional pixel-level sharpness/exposure and duplicate-candidate metrics
python -m pip install -r requirements-image.txt

# Faster header/timing diagnostics without decoding pixels
python scripts\urban_mapper.py analyze-session .\data\raw\session_20261211 --skip-image-pixels
```

It reports actual JPEG header dimensions, capture-result pairing, image and
IMU timing statistics, GNSS accuracy distributions, elapsed-realtime overlap,
optional per-image sharpness/exposure diagnostics and duplicate-image candidates,
and explicit processing gates. It does not modify the source UCP and refuses
to write a report inside it. Read
[`docs/26-ucp-session-analysis.md`](docs/26-ucp-session-analysis.md).

## Repository map

```text
apps/android/urban-capture/     Android Camera2 + IMU + GNSS UCP field recorder
apps/desktop/urban-mapper/       C++ workstation diagnostics
python/urban_mapping/            Python UCP archive import/validation/analysis, LAS/LAZ, PNOA and map-release tools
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

Capture a short stationary session and a controlled walking segment on the
Vivo, export each UCP ZIP, and review `analyze-session` reports. Use the actual
sensor intervals, JPEG dimensions and GNSS accuracy to decide the next device
experiments. Camera/IMU time alignment remains blocked while Camera2 reports
`unknown`; do not integrate VIO until the synchronization experiment and
intrinsic/extrinsic calibration are established.
