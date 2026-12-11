# Implementation status — v0.5.1 development snapshot

This repository now contains workstation tooling for UCP lifecycle management,
PNOA inventory and PDAL processing orchestration, COLMAP reconstruction
orchestration, Blender asset preparation, foundational C++ algorithms,
versioned UrbanMap releases and incremental deltas. It is not yet an end-to-end
city capture/reconstruction application.

## Implemented and locally tested

### Workstation Python tooling

- UCP CLI: `create-session`, `append-frame`, `finalize-session`, `validate-session`, `inspect-session`.
- UCP frame index, monotonic timestamp and clock-domain consistency checks.
- Atomic local JSON/image writes, SHA-256 frame hashes, package checksum inventory, path traversal/symlink rejection and orphan-frame detection.
- Validation of frame metadata and IMU/GNSS CSV record counts.
- PNOA LAS/LAZ inventory scanner with stable asset IDs, streaming SHA-256, preservation of user-entered provenance, optional `pdal info --summary` extraction and metadata sidecars.
- PNOA inventory auditor for missing files, duplicate IDs/names, malformed or changed SHA-256 values and metadata gaps.
- Dependency-free LAS/LAZ public-header and VLR inspection (LAS 1.0–1.4 headers; extended point counts and points-by-return; scales, offsets, bounds; CRS-related VLRs). The LAS 1.4 record IDs 2111 (Math Transform WKT) and 2112 (Coordinate System WKT) are distinguished correctly.
- PNOA tile source audit with streaming SHA-256, filename/epoch extraction, optional pyproj WKT interpretation, header-derived density, return-counter summary, footprint GeoJSON and 100 m management subtile grid.
- Optional chunked `laspy`/`lazrs` decoder implementation for actual classification/return histograms, 10 m density raster, 0.5 m non-interpolated ground-class raster and deterministic RGB PLY preview. The decoder verifies decoded return counts against LAS 1.4 header counters, checks every point against header bounds, accounts for partial raster edge-cell area and stages outputs before atomic publication.
- UrbanMap release creation, tile asset packaging, per-tile hashes, full package checksums and validation.
- Finalized map releases are immutable through the CLI; create a new release to change content.

### C++ core

- C++17 `urban_core` static library.
- Deterministic `TileSchemeIndex`, including negative tile indices and exact-boundary semantics.
- Configurable `KeyframePolicy` with independent hard rejection gates and normalized weighted scoring.
- Optional PROJ-backed C++ coordinate transformer with traditional GIS axis-order normalization, local grid search paths and explicit vertical-datum mismatch rejection.
- C++ diagnostic CLI: `version`, `tile-id`, `keyframe-score`, `coord-transform`.

### Workstation processing orchestration (new in this iteration)

- PDAL pipeline builders and runner for XYZ voxel previews, class-2 ground
  DEM rasterization and XY LAZ splitter views. Plans are unit-tested without
  PDAL; execution against real PNOA is still an external validation task.
- COLMAP CLI orchestration for feature extraction, sequential/exhaustive
  matching, sparse mapping, optional dense stereo, fusion and Poisson meshing.
  Command planning is unit-tested; actual reconstruction has not been run.
- Blender background script for basic mesh LOD duplicates, collision proxy and
  GLB export. Blender API compatibility and output quality remain unverified.
- UrbanMap delta builder/validator/installer with add/replace/delete operations,
  base-release matching, checksums and staging-directory atomic installation.
  Android-side activation and crash-recovery semantics remain pending.

### Contracts and CI

- Draft 2020-12 JSON Schemas for UCP manifest, frame index, sensor status and UrbanMap release manifest.
- Synthetic examples and a repository-wide JSON/schema validation script.
- CI workflow for C++ build/tests, Python tests and JSON Schema validation.
- Architecture, data-format, time/coordinate, PNOA, development, UCP, Android-component and release-package documentation.

## Android implementation present, but not device/build validated here

- Camera2 and Android sensor capability inventory (`DeviceProfileProbe`).
- Minimal screen to generate and export a local JSON device profile.
- UCP writer for images and raw accelerometer/gyroscope CSV records, including SHA-256 finalization.
- `AndroidSensorRecorder` using native `SensorEvent.timestamp`, recording accelerometer and gyroscope samples and measuring average delivered event rate.
- Pure Kotlin `KeyframeSelector` with C++-aligned configurable quality gates/scoring (metric extraction is not implemented).
- Pure Kotlin `CaptureSessionController` with preflight, degraded-sensor consent, stream lifecycle ordering and incomplete-session handling; Android backend integration remains pending.

**Important:** this environment does not contain a verified Android SDK/Gradle
build toolchain. The Android module has not been compiled or run. It must be
built in Android Studio and tested on the Vivo Y33s before relying on it. The
current app does not yet expose a complete manual camera capture workflow.

## Not implemented yet

- Full Camera2 preview/still-capture workflow wired to the UCP writer.
- GNSS acquisition, permissions, raw location stream, measured update rate and altitude-reference metadata.
- Calibration capture/solver for intrinsics, camera-IMU extrinsics, temporal offset and rolling shutter.
- Robust Android crash recovery/reopening of incomplete sessions.
- On-device VIO/visual tracking and adaptive keyframe selection using actual image features/parallax.
- PNOA download integration, full EVLR interpretation and validation of the real LAZ compressed chunk stream. The optional `laspy[lazrs]` decoder and analysis pipeline are now implemented, but have not yet been executed against the supplied LAZ in this sandbox.
- Actual classification histogram, local-density raster, ground raster and RGB 3D preview for the supplied tile remain pending that decoder run. The header-derived footprint and 100 m administrative subtile grid are available now.
- Advanced terrain interpolation and phone reference-map generation.
- Selection and validation of the real vertical grid/geoid pipeline and datum transformation for the target PNOA/GNSS combination.
- Offline SLAM, loop closure, bundle adjustment and globally optimized trajectory.
- COLMAP sparse/dense reconstruction orchestration now exists; actual dataset runs, trajectory export, registration, point-cloud fusion and facade meshing remain unvalidated or unimplemented.
- Basic Blender LOD/collision-proxy/GLB script exists; production asset cleanup, texture baking and game-engine validation remain unimplemented.
- Android-side incremental map activation, crash recovery and rollback UI (desktop delta generation, validation and staging installation are implemented).
- Mobile map viewer and surface-level coverage UI.

## Decisions deliberately left open

- Whether OpenVINS or ORB-SLAM3 is the baseline VIO/SLAM engine after device/data experiments.
- Exact image stream configuration supported reliably by the target phone.
- PNOA tile epochs and derived-product availability for the first selected Zaragoza block.
- Vertical datum transformation resources for the selected source data.
- Final keyframe scoring weights/thresholds after downstream reconstruction ablations.
- Long-term binary encoding for high-rate IMU and image metadata.
- Repository software license and external-data redistribution policy.

## Verified in this development environment

- CMake C++ build succeeds.
- CTest: 1/1 test executable passed with PROJ enabled and with PROJ disabled.
- Python unit tests: 48 tests covering UCP, LAS/LAZ header inspection and WKT VLR identifiers, PNOA inventory/audit, real-tile report/footprint/subtile contracts, synthetic chunked decoding and raster/PLY publication, map packages, PDAL pipeline planning and COLMAP command planning.
- Kotlin/JVM core test harness was not rerun in this iteration because `kotlinc` is unavailable in the current environment; previous development snapshot reported it passing.
- JSON syntax and five representative schema/example pairs validate.
- Example UCP validation passes with expected warnings because it is an unfinalized synthetic package with no UTC clock mapping.
- Example C++ tile-index, keyframe-score and PROJ coordinate-transform CLI commands execute successfully.
- LAS/LAZ header inspection tests cover LAS 1.2/1.4, WKT VLRs, absent CRS metadata, malformed headers and extended point counts.
- End-to-end synthetic UrbanMap release create/add/finalize/validate tests pass, including tamper detection.

These checks do not establish the metric accuracy, device compatibility or
visual quality of a future Zaragoza reconstruction. PDAL, COLMAP and Blender
execution against real inputs remains an external integration/quality gate.
