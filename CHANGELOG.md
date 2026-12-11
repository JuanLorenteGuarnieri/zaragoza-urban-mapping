## 0.5.1 — PNOA decoder hardening and reproducible audit products

### Fixed and improved
- Compare decoded LAS 1.4 return histograms with the nested extended-header report values.
- Validate every decoded XYZ sample against the source header bounds with a scale-derived quantization tolerance.
- Correct PLY vertex counts, calculate density using true partial-edge cell areas, and preserve zero-density cells as valid values.
- Publish decoded products atomically from a staging directory and record SHA-256/size for each product.
- Header-only audit CLI now writes a checksums manifest; source LAZ SHA has a separate verification file.
- Added Windows 11 / PowerShell instructions and corrected the first-return percentage in the tile report.

### Verification
- 48 Python unit tests pass, including a synthetic end-to-end chunk-decoder test and failure-cleanup test.
- Project JSON/schema validation passes (16 JSON files, five schema/example pairs).
- C++ CTest passes with PROJ enabled and disabled.
- The user-supplied LAZ header/hash audit was rerun successfully. Its compressed point records remain undecoded here because `laspy`/`lazrs` are not installed and package installation is unavailable.

## 0.5.0 — first real PNOA source-tile integration

### Added
- Audited the user-supplied `PNOA_2023_ARA_673-4613_H30_NPC02.laz` source by header, VLRs, extended point/return counters and streaming SHA-256.
- Corrected LAS VLR semantics: record 2111 is OGC Math Transform WKT; record 2112 is OGC Coordinate System WKT.
- Added CRS interpretation from WKT, explicit separation of horizontal WKT from externally documented PNOA vertical reference, RFC 7946 tile footprint and 100-cell 100 m management grid.
- Added optional chunked `laspy`/`lazrs` decoding to produce actual class/return histograms, point-density GeoTIFF, raw ground-class raster and RGB PLY sample.
- Added first-real-tile documentation, source audit metadata, inventory entry and schema validation.

### Verification
- 43 Python unit tests pass; the real source header, WKT and SHA-256 have been inspected.
- Report schema, project JSON validation, CLI help checks and C++ tests are run in the repository validation workflow.
- Full decoding of the supplied LAZ is not claimed: the current sandbox lacks a LAZ decoder and cannot install it. The decoder pipeline remains to be run on the workstation.

### Known limitations
- The real point stream, actual classification distribution, per-cell density and geometry preview remain unavailable until the optional decoder is run.
- Android has not been built with the Android SDK or tested on the physical phone.
- VIO/SLAM, georeferencing, street-level reconstruction/fusion and mobile map activation remain incomplete.

# Changelog

## 0.4.0 — development snapshot

### Added
- PDAL pipeline planning/execution for voxel-decimated XYZ previews, ground-class DEM rasterization and XY LAZ splitting.
- COLMAP sparse/dense reconstruction CLI orchestration with reproducible command plans.
- Blender background preparation script for mesh LODs, collision proxy and GLB export.
- Checksummed UrbanMap delta creation, validation and staging-directory installation with add/replace/delete operations.
- Documentation for PNOA processing, COLMAP reconstruction, game-asset preparation and incremental map updates.

### Verification
- 36 Python unit tests pass, including PDAL plan/runner mocks, COLMAP plan/runner mocks and delta create/validate/apply tests.
- C++ CTest suite passes with PROJ enabled and disabled.
- JSON Schema and repository validation pass.
- PDAL, COLMAP and Blender execution against real datasets remains unverified.

### Known limitations
- Android has not been built with the Android SDK or tested on the physical phone.
- Camera2 capture UI, GNSS logging, calibration, VIO/SLAM, georeferencing, facade fusion and mobile delta activation remain incomplete.
- No real PNOA datasets or street-capture imagery are included.

## 0.3.0 — development snapshot

### Added
- End-to-end local UCP lifecycle commands for creating sessions, indexing images, finalizing checksums and validating captured packages.
- PNOA LAS/LAZ inventory scanner and non-mutating integrity/provenance auditor.
- Dependency-free LAS/LAZ public-header and VLR inspector, including LAS 1.4 extended point counts and header consistency checks.
- UrbanMap release packager and validator with per-tile SHA-256, full-release checksums and immutable finalized packages.
- C++17 tile index, keyframe scoring policy and optional PROJ-backed coordinate transformation.
- Kotlin capture state machine, keyframe scoring core, raw IMU recorder and UCP writer primitives.
- JSON Schema contracts, synthetic examples, test harnesses and architecture/format documentation.

### Verification
- 23 Python unit tests pass.
- C++ CTest suite passes with PROJ enabled and disabled.
- Kotlin/JVM core tests pass.
- 11 repository JSON files parse and four representative schema/example pairs validate.

### Known limitations
- Android has not been built with the Android SDK or tested on the physical phone.
- Camera2 capture UI, GNSS logging, calibration, VIO/SLAM, dense reconstruction, point-cloud fusion and game-asset generation remain incomplete.
- No real PNOA datasets or street-capture imagery are included.
