# Implementation status — v0.7.0 development snapshot

This version incorporates the user's updated project ZIP and Vivo V2109 device
profile, continues the Android offline-capture workflow, and adds a safe desktop
import path for Android-exported UCP ZIPs. The repository is still an
engineering foundation, not an end-to-end city reconstruction application.

## Implemented and locally tested

### Workstation: UCP and Android hand-off

- UCP 0.1.0 workstation builder/validator retained for compatibility; UCP 0.2.0
  Android data semantics are validated by clock domain, frame metadata, IMU/GNSS
  CSV headers, units, monotonicity and altitude reference.
- `import-session-zip` safely imports nested Android ZIPs and flat UCP ZIPs.
  Extraction is staged and rejects path traversal, absolute/drive-qualified
  paths, Windows ADS/reserved names, duplicate case-insensitive paths, symlinks,
  special files, encrypted entries, excessive member counts and excessive
  uncompressed size. The destination appears only after UCP validation passes.
- Import accepts diagnostically useful `incomplete` sessions without relabelling
  them closed; all validation warnings remain available in the import report.
- Existing UCP validation detects orphan frame files, missing files, bad hashes,
  inconsistent stream counts and invalid clock-domain claims.
- PNOA LAS/LAZ inventory, header/VLR inspection, source auditing, hash checking,
  footprint and 100 m subtile-grid generation remain implemented.
- Optional chunked `laspy`/`lazrs` decoder, PDAL pipeline runner, COLMAP
  orchestration, Blender LOD/collision/GLB script, map-release/delta tooling and
  C++ coordinate/tile/keyframe foundations remain implemented. Their execution
  against real source tiles and photographic datasets is still a separate
  validation gate.

### Android UrbanCapture source

- Foreground-only capture UI integrated with `CaptureSessionController` and
  `AndroidCaptureBackend`.
- Camera2 rear-camera preview plus manual JPEG still capture; largest advertised
  modes are tried first with deterministic fallback when preview/JPEG stream
  configuration is rejected.
- JPEG image buffers are paired with `CaptureResult` using `SENSOR_TIMESTAMP`;
  exposure, ISO, focus distance, sensor orientation and image dimensions are
  indexed. Callback-arrival elapsed realtime is stored separately.
- Low-storage refusal, one capture in flight, async JPEG persistence and
  wait-for-outstanding-keyframe shutdown behaviour.
- Calibrated and uncalibrated accelerometer/gyroscope collection, preserving
  native `SensorEvent.timestamp`, axes, native units, per-sample accuracy and
  uncalibrated bias estimates. Delivered mean rates are recorded after stop.
- Optional GPS-provider capture with `Location.elapsedRealtimeNanos`, UTC,
  horizontal/vertical accuracy, speed/bearing and their uncertainties,
  provider, mock flag and explicit WGS84 ellipsoidal altitude reference.
- UCP 0.2.0 writer, SHA-256 file inventory, explicit camera clock domain,
  append-only IMU/GNSS CSV streams and Android ZIP export.
- Startup recovery for sessions left in `recording`: mark `incomplete`, discard
  abandoned atomic-write temporaries, truncate only a partial final CSV row,
  recompute counts, rebuild checksums and offer the newest session for export.
  Recovery does not invent an end time or set `status=closed`.
- Recovery preserves UCP 0.1.0 or 0.2.0 stream-format labels based on the
  original manifest version.

### Device profile facts supplied by the user

- Vivo V2109 / 2109_EEA, Android 13 / API 33.
- Rear Camera2 ID 0, hardware level FULL, active array 4080 × 3060, focal length
  about 3.96 mm; maximum advertised JPEG/YUV and RAW_SENSOR dimensions
  4080 × 3060.
- Rear camera timestamp source is `unknown`; direct camera/IMU/GNSS timestamp
  fusion is therefore deliberately disabled pending a dedicated synchronization
  experiment.
- Physical accelerometer and gyro advertise 5000 µs minimum delay (nominal
  200 Hz based on the advertised minimum, not a measured sustained rate).
  Calibrated and uncalibrated variants are available.
- These are capability-profile facts, not measured throughput, accuracy,
  calibration or thermal guarantees.

The user reports having built/installed and tried an APK from the uploaded
project and provided a profile generated on the Vivo. This environment has no
configured Android SDK, so the modified v0.6.0 source in this workspace has not
been independently rebuilt into an APK; it needs a fresh Android Studio build
and device regression run.

## Not implemented or not yet validated

- Continuous tracking video/frame stream and automatic keyframe selection from
  measured overlap, parallax, blur, exposure and novelty. The current Android
  app only captures manual still keyframes.
- Camera2/IMU temporal synchronization. The supplied rear-camera timestamp
  source is UNKNOWN; callback arrival timestamps are not an acceptable proxy for
  exposure time. A measured offset/drift model with uncertainty is required.
- Intrinsic calibration, camera-IMU extrinsics, IMU noise/bias calibration and
  rolling-shutter characterization.
- Real sustained Camera2 stream throughput, sensor event distributions,
  dropped samples, GNSS accuracy and thermal tests on the Vivo after rebuilding
  this exact source state.
- On-device VIO/SLAM, loop closure, bundle adjustment and georeferenced
  trajectory optimization.
- Actual class histograms, 10 m density raster, ground raster and point-cloud
  preview from the supplied PNOA LAZ. Only header-derived audit/footprint/subtile
  products are included in this uploaded tree; the LAZ point stream has not been
  decoded into geometry here.
- PNOA-to-street reconstruction registration, photogrammetric depth fusion,
  facade meshing, terrain interpolation and validated vertical datum conversion.
- Mobile map viewer, incremental map activation UI and rollback on Android.
- Production game-ready texture baking, material creation and game-engine QA.

## Decisions deliberately left open

- Which VIO/SLAM engine to adopt after a synchronized field dataset exists.
- Whether JPEG or the advertised RAW_SENSOR stream should be the primary image
  input after photogrammetric quality and size tests.
- The temporal camera/IMU mapping for the Vivo UNKNOWN timestamp source.
- Final keyframe thresholds/weights after actual COLMAP matching and geometric
  reconstruction tests.
- Vertical grid/geoid model and exact transformation chain for PNOA/GNSS.
- Permanent binary format for high-rate IMU streams after throughput tests.
- Project software license and external-data redistribution policy.

## Verified in this development environment (v0.7.0 snapshot)

- Python unit tests: 83 passed; 5 errors are missing optional dependencies
  (`rasterio`, `pyproj`), not permission or logic failures. All symlink and
  permission-sensitive tests pass (WinError 1314 resolved with sufficient
  privilege).
- JSON/schema validation: 23 JSON files and 8 representative schema/example
  pairs validated (`validate_project.py` OK).
- C++17 CMake build with Ninja generator + MSVC x64; CTest passes
  (`urban_core_tests`: 1/1).
- CLI help, UCP archive import and session-analysis output safety tests pass
  using synthetic UCP packages.

Certified here: real PNOA LAZ tile decode (`PNOA_2023_ARA_672-4613_H30_NPC02.laz`,
9,084,799 points decoded; products in
`data/processed/pnoa/zaragoza_672-4613/decoded_001/`).

Not certified here: Android Gradle/APK build (APK compiled at
`app/build/outputs/apk/debug/app-debug.apk` but not re-verified against the
latest source state in this environment without a physical device regression),
physical camera/IMU/GNSS behaviour, PDAL/COLMAP/Blender runs against real data,
metric accuracy or quality of the eventual Zaragoza reconstruction.


## v0.7.0 — Workstation session diagnostics

- Added `python/urban_mapping/session_analysis.py` and CLI command
  `python scripts/urban_mapper.py analyze-session <ucp-directory>`.
- Analyses UCP 0.1.0 and 0.2.0 after successful structural/hash validation.
- Reports frame and callback timestamp statistics independently, image
  resolution distribution, JPEG SOF-header dimensions, image sizes and missing
  capture-result metadata.
- Optional Pillow/NumPy thumbnail analysis reports a Laplacian-variance
  sharpness proxy, luminance/clipping fractions, exact duplicates and adjacent
  perceptual-hash near-duplicate candidates. Metrics are heuristic and do not
  auto-remove or reject images. `--skip-image-pixels` disables optional decoding
  while retaining all structural/timing checks.
- Reports IMU cadence by physical/logical sensor ID, long-interval heuristics,
  GNSS accuracy percentiles, mock fixes, altitude reference counts and GNSS/IMU
  elapsed-realtime overlap.
- Blocks camera/IMU timestamp fusion for Camera2 `UNKNOWN`; `REALTIME` is only
  treated as clock-domain comparability, never as proof of synchronization or
  camera-IMU calibration.
- Reports unresolved gates for intrinsics, extrinsics, image overlap and metric
  georeferencing; no motion or overlap is inferred from a manual frame index.
- External JSON report output does not mutate UCP and is atomically written.
- Latest verification: Python `pytest` suite 88 passed; Kotlin/JVM core tests
  passed; C++ build and CTest passed. Android APK build remains unverified here
  because this runtime lacks an Android SDK and network access to download the
  Gradle distribution.
