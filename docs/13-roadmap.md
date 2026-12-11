# 13 — Implementation roadmap

The project should advance through small vertical slices. Avoid implementing the complete Android app before proving that the reference data, calibration and offline package format work.

## Phase 0 — Repository and data contracts
- [x] Review project scope and architecture.
- [x] Create initial UCP and UrbanMap schema revisions (still pre-1.0 contracts).
- [x] Add Draft 2020-12 schema validation and examples to CI.
- [x] Define the initial horizontal CRS and explicit unknown-vertical-datum handling.
- [ ] Decide repository license and external-data policy.

**Exit:** schemas and examples validate; coordinate/time conventions are unambiguous.

## Phase 1 — PNOA data pipeline
- [x] Download a small Zaragoza LAZ sample and record source metadata.
- [x] Add local LAS/LAZ inventory, SHA-256 scanner and optional PDAL summary extraction.
- [x] Add inventory completeness and optional full-hash audit.
- [x] Inspect LAS/LAZ public headers, bounds, scales, point counts and CRS-related VLR evidence.
- [x] Cross-check inspector output against PDAL/GDAL and authoritative classification, CRS, vertical-datum and acquisition metadata for a real Zaragoza tile.
- [x] Implement PDAL pipeline for a preview and simplified local reference cloud.
- [x] Implement ground-class DEM rasterization pipeline.
- [x] Implement XY LAZ splitter pipeline for management tiles.
- [x] Split a test area into management tiles (zaragoza_672-4613, 10×10 grid).
- [ ] Export a tiny phone map package.

**Exit:** an independently inspectable PNOA-based 3D reference for one small area (tile zaragoza_672-4613 decoded; products in data/processed/pnoa/zaragoza_672-4613/decoded_001/).

## Phase 2 — Phone capability and calibration study
- [x] Implement Camera2/SensorManager advertised-capability inventory and JSON export.
- [x] Run the inventory on the Vivo V2109 and inspect the real report (device profile exported).
- [ ] Record sustained camera timestamps and measured sensor event rates under load.
- [ ] Calibrate camera intrinsics and camera-IMU extrinsics.
- [ ] Measure rolling-shutter/focus/exposure limitations.
- [ ] Run a repeatable indoor/outdoor capture test.

**Exit:** a device profile and calibration with measured limitations.

**Note:** The Vivo V2109 profile reports Camera2 timestamp source `unknown`.
Direct camera/IMU/GNSS temporal fusion remains blocked pending a dedicated
synchronization experiment. v0.8.0 fixes the old zero-microsecond request by
using an explicit IMU interval and declaring
`android.permission.HIGH_SAMPLING_RATE_SENSORS`; it must still be rebuilt and
regression-tested on the Vivo device.

## Phase 3 — Minimum offline capture app
- [x] Implement a versioned Android UCP writer for images and raw IMU CSV.
- [x] Implement accelerometer/gyroscope recording with native timestamps and measured average rates.
- [x] Implement frame indexing and SHA-256 package finalization in the writer.
- [x] Add Camera2 preview/still capture and wire it to the UCP writer.
- [x] Add GNSS logging and accuracy metadata.
- [x] Add robust crash recovery and on-device UCP validation.
- [x] Block live-session export and verify the checksum inventory before ZIP creation.
- [x] Add optional YUV tracking-image stream with Camera2 JPEG-only fallback.
- [ ] Add feature tracking, optical flow and automatic keyframe selection.
- [ ] Add basic map/position/coverage viewer.
- [ ] Build and device-test the v0.8.0 Android APK with local Android SDK.

**Exit:** a closed UCP can be copied and validated on the workstation without network access. Android APK build and Vivo physical-device regression are still pending for this source snapshot.

## Phase 4 — Trajectory and georeferencing
- [ ] Implement importer and validation report.
- [ ] Integrate one VIO/SLAM baseline.
- [ ] Export camera trajectory with conventions/covariance.
- [x] Add an optional PROJ-backed C++ coordinate transformer with strict vertical-datum mismatch rejection.
- [ ] Configure and validate the actual local vertical grid/geoid pipeline for the selected PNOA and GNSS datums.
- [ ] Validate against independent checkpoints.

**Exit:** reproducible trajectory and documented external alignment error.

## Phase 5 — Street reconstruction and fusion
- [x] Implement COLMAP CLI orchestration for sparse SfM (real representative sequence still pending).
- [x] Implement optional COLMAP dense MVS/fusion/Poisson meshing command sequence (GPU/data validation still pending).
- [ ] Clean and inspect point cloud.
- [ ] Register compatible geometry with PNOA.
- [ ] Produce a facade mesh and texture.
- [ ] Store source provenance and quality reports.

**Exit:** one street segment with convincing, metrically checked facade geometry.

## Phase 6 — Tile publishing and game assets
- [x] Implement versioned UrbanMap release creation, tile asset packaging, checksums and validation.
- [x] Design and implement add/replace/delete delta semantics and a staging/atomic-rename workstation installer.
- [ ] Integrate equivalent atomic activation, crash recovery and rollback on Android.
- [ ] Export incremental phone update package.
- [x] Implement initial Blender LOD/collision/GLB preparation script (quality and engine validation still pending).
- [ ] Generate LODs, textures and collision meshes.
- [ ] Test GLB import in a separate viewer/engine.

**Exit:** a new map release updates the phone viewer and exports reusable game assets.

## First recommended experiment

Choose one short, accessible street segment with varied facade texture and a nearby open area for GNSS. Start with one PNOA tile and a short phone session. The first experiment is intended to discover failure modes, not to maximize city coverage.
