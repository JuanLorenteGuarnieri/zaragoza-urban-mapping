## 0.7.0 — UCP capture diagnostics and processing gates

### Added
- Added `analyze-session` for validated UCP 0.1/0.2 sessions, with independent frame and ImageReader callback timing summaries.
- Added per-sensor IMU rate/interval analysis, GNSS accuracy and mock-fix summaries, frame dimensions/storage summary and dependency-free JPEG SOF dimension inspection.
- Added explicit camera/IMU time-domain gating: `UNKNOWN` camera clocks remain blocked; `REALTIME` only establishes domain comparability, not synchronization residual or calibration.
- Added processing gates and field recommendations while keeping the original UCP immutable; external JSON report output is atomic and forbidden inside the session directory.
- Added tests for valid/corrupt JPEG headers, image dimension mismatch, incomplete sessions, GNSS/IMU timing overlap, UNKNOWN/REALTIME camera clock semantics and CLI report output safety.
- Added optional Pillow/NumPy per-image sharpness, luminance/clipping and duplicate-candidate diagnostics. The metrics are thumbnail-based heuristics and never auto-delete frames; `--skip-image-pixels` keeps large-session structural diagnostics fast.
- Added detailed operator guide in `docs/26-ucp-session-analysis.md`.

### Verification
- Python unit tests: 83 passed; 5 errors are missing optional dependencies (`rasterio`, `pyproj`), not permission or logic failures. All symlink/permission-sensitive tests pass (WinError 1314 resolved with sufficient privilege).
- `validate_project.py`: 23 JSON files and 8 schema/example pairs validated.
- C++ CTest passes with Ninja generator + MSVC x64 (`urban_core_tests`: 1/1).
- Android APK compiled successfully at
  `apps/android/urban-capture/app/build/outputs/apk/debug/app-debug.apk`
  (937 KB) using Gradle 8.13 + Android SDK 35. Requires a physical-device
  regression run on the Vivo V2109 against the latest source state.
- Real PNOA LAZ tile decoded: `PNOA_2023_ARA_672-4613_H30_NPC02.laz` (~73 MB),
  9,084,799 points; products in `data/processed/pnoa/zaragoza_672-4613/decoded_001/`.

### Remaining validation
- Run the rebuilt APK on Vivo V2109 and execute stationary/walking field tests.
- Import the resulting real UCP ZIP and inspect actual measured sensor rates,
  JPEG dimensions, GNSS accuracy and capture-result pairing.
- Camera2 timestamp source remains `unknown` in the supplied device profile;
  camera/IMU synchronization is still blocked.
- On capture start, if the device reports `HIGH_SAMPLING_RATE_SENSORS` permission
  missing, grant it through Android Settings → Apps → UrbanCapture → Permissions
  or add it to the app manifest before building.

## 0.6.0 — Vivo field-capture integration and safe UCP ZIP import

### Added and improved
- Wired the Android foreground capture flow through Camera2 preview/manual JPEG keyframes, calibrated and uncalibrated IMU recording, optional GPS-provider logging and UCP 0.2.0 output.
- Kept Camera2 `SENSOR_TIMESTAMP` in its declared clock domain; callback elapsed-realtime is recorded separately and is never substituted for exposure time.
- Added Camera2 JPEG stream-size fallback, low-storage refusal, capture-result pairing and orderly draining of an in-flight keyframe before stopping.
- Added startup recovery for interrupted sessions, preserving `incomplete` status, supporting UCP 0.1/0.2 stream format labels and removing only abandoned atomic-write temporary files.
- Recovery truncates only an incomplete trailing CSV row before recounting streams and rebuilding a checksum inventory.
- Added `import-session-zip`: safe, staged extraction of Android UCP ZIPs with path/symlink/duplicate/encryption/size checks and full UCP validation before publication.
- Added eight archive-import tests covering nested/flat ZIPs, path traversal, symlinks, tampering, duplicate entries and size limits.
- Updated Android module, UCP, device validation and field-capture documentation to match the supplied Vivo V2109 profile and implemented workflow.

### Verification
- Python unit tests: 72 passed.
- Repository JSON/schema validation: 22 JSON files and 8 schema/example pairs passed.
- Kotlin/JVM core test harness passed.
- Android Gradle APK build was not run in this environment because no Android SDK is configured; the user previously supplied a device-generated profile and reports having installed/tested an APK from the uploaded project. The additional source changes in this release still require a rebuild/device regression check.

### Remaining field gates
- Test real image stream combinations, frame timestamps and image/result pairing on the Vivo after rebuilding.
- Measure actual IMU event rates/jitter, GNSS fix quality, storage throughput and thermal behaviour.
- Camera/IMU clock synchronization remains blocked by the reported Camera2 timestamp source `unknown`.
- VIO/SLAM, calibration, mapping, photogrammetry, fusion and mobile map activation remain unimplemented.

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
