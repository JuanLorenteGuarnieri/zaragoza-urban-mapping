# Implementation status — v0.8.0

This document is the authoritative implementation and verification snapshot for
v0.8.0. It distinguishes code that is implemented and covered by automated
checks from integrations that still require an Android device, source LAZ or
photographic dataset, or external applications.

## Release summary

v0.8.0 closes the reported Android IMU-start failure at source level, hardens
session export, adds an optional continuous low-resolution Camera2 image stream,
records more capture metadata, adds checkerboard intrinsic calibration, and
provides a reproducible UCP-to-COLMAP workspace bridge. It also improves session
diagnostics and repairs/audits the PNOA tile's delivered artifacts.

**Important:** this runtime did not produce or install a new Android APK. The
source changes compile only partially through the JVM-testable Kotlin core;
the Android application still needs an Android SDK/Gradle build and a physical
Vivo V2109 regression test. The fix is implemented in source, not yet proven on
the user's handset.

## Implemented in v0.8.0

### Android capture reliability

- Declares `android.permission.HIGH_SAMPLING_RATE_SENSORS` in the application
  manifest. It is a normal install-time permission, not a runtime-dialog
  permission.
- Replaces `SensorManager.SENSOR_DELAY_FASTEST` (0 µs) with an explicit sampling
  period of at least 5,000 µs. A device sensor's advertised `minDelay` is
  respected when it is slower than 5,000 µs; missing/invalid minimum-delay
  metadata falls back to 5,000 µs.
- For the supplied Vivo V2109 profile, accelerometer and gyroscope report
  `min_delay_us=5000`; the new request is therefore 5 ms (a nominal 200 Hz
  request), not a claim that the phone sustains 200 Hz.
- Records requested periods and measured event cadence/statistics separately,
  including sample counts, timestamp span, interval min/mean/max, large gaps and
  out-of-order events. The request period is a hint; `SensorEvent.timestamp`
  remains the source for actual rate analysis.
- Increments Android `versionCode` to 2 and sets `versionName` to `0.8.0`.

### Camera capture and tracking stream

- Retains high-resolution manual JPEG keyframes with paired `TotalCaptureResult`
  metadata where provided by the HAL: exposure, ISO, focus distance, focal
  length, AF/AE state and crop region.
- Adds a best-effort simultaneous `YUV_420_888` tracking image stream, initially
  targeting a 640×480-class output at 10 FPS where the camera HAL accepts the
  preview + JPEG + YUV combination.
- Converts tracking YUV images to JPEG asynchronously through a bounded writer
  queue. Queue pressure is bounded and dropped/throttled counts are recorded.
- If the HAL rejects the combined stream, falls back to manual JPEG capture and
  records the reason in `tracking/tracking_status.json`.
- The tracking stream is a sequence of images only. Optical flow, feature
  tracking, baseline/parallax estimation and automatic keyframe selection are
  not implemented by this release.

### Session finalization and export safety

- Disables export during preparation, ready, recording, stopping, validation
  and while a document-picker export is pending.
- Pins the source session directory before opening the Android Storage Access
  Framework picker and prevents starting a replacement capture while the picker
  is active.
- Exports only `closed` or recovered `incomplete` UCP sessions; it never
  relabels an incomplete session as closed.
- Verifies the complete SHA-256 inventory before ZIP creation and again before
  reading entries. Missing, additional, temporary, duplicate, unsafe or
  symbolic-link paths are rejected.
- Emits ZIP entries in deterministic relative-path order.

### Workstation: UCP analysis and COLMAP bridge

- Session analysis covers UCP 0.1/0.2 structure, integrity, JPEG dimensions,
  frame and callback timestamp statistics, sensor rates, GNSS accuracy and
  camera clock-domain limitations.
- Separates tracking-image cadence/drop statistics from manual keyframe
  statistics. It reports whether the optional tracking stream configured,
  actual recorded frame count, drop/throttle counts and rates derived from
  Camera2 sensor timestamps.
- Image-pixel diagnostics (when Pillow/NumPy are installed) estimate sharpness,
  luminance, clipping and near-duplicate candidates. These are review hints,
  not calibrated camera-quality measurements and do not delete data.
- `colmap-from-session` validates a closed UCP, selects high-resolution
  keyframes by default, copies them to a separate COLMAP workspace, checks
  dimensions/camera ID/crop/orientation/hash consistency and writes a command
  plan plus frame-to-UCP mapping.
- A supplied measured calibration is checked against the captured Camera2 ID
  and image dimensions. Device physical metadata can only seed an approximate
  camera model and is explicitly labelled as such.
- COLMAP sparse/dense execution is orchestrated externally; the bridge does not
  claim to implement SfM or georeferencing itself.

### Intrinsic calibration

- Adds an OpenCV checkerboard calibration tool with configurable inner-corner
  dimensions, physical square size, minimum view count and per-view error
  reporting.
- Produces a separate versioned JSON calibration with accepted/rejected image
  names, RMS and per-view reprojection errors, and warnings.
- Calibration output is published atomically and refuses accidental overwrite.
- Calibration is valid only for the camera ID, dimensions and crop/focus mode
  used to collect the target images. The example calibration file is explicitly
  illustrative and must never be treated as a measured Vivo calibration.

### PNOA data integrity

- Adds an artifact audit that verifies source-report size/SHA-256 values and
  recognizes exact CSV content after CRLF/LF newline normalization.
- The delivered `classification_counts.csv` and `return_counts.csv` have the
  expected semantic content; their line-ending normalization reproduces the
  original recorded hashes.
- Both TIFF products match their recorded hashes.
- `preview_sample.ply` is still missing from the uploaded project snapshot.
  The LAZ source is not included in this repository ZIP, so this release does
  not fabricate or silently replace that missing geometry artifact.

### Contracts and documentation

- Updates UCP frame and sensor-status schemas for new Camera2 and sampling
  diagnostics; adds tracking-status and camera-intrinsics calibration schemas.
- Updates device validation, field-capture, development setup, roadmap and
  workstation workflow documentation.
- Adds `docs/27-v0-8-capture-reliability-and-colmap.md` as the detailed v0.8.0
  operator and engineering guide.

## Verified in this development environment

The following checks were executed against this v0.8.0 working tree:

- Python `pytest`: **100 passed**.
- Kotlin/JVM core test harness: passed.
- C++17 CMake build with PROJ enabled and CTest: passed (1/1 test).
- Repository JSON syntax and representative JSON Schema validation: passed.
- PNOA artifact audit: both TIFF hashes verified; both CSVs matched after
  newline normalization; missing `preview_sample.ply` is reported as an
  outstanding artifact, not treated as a successful full audit.

Not verified in this environment:

- Android Gradle APK build and install; no configured Android SDK is available
  here, and a device test cannot be performed from this workstation runtime.
- The exact start-session permission fix on the physical Vivo V2109.
- The Camera2 preview + JPEG + YUV stream combination and sustained 10 FPS.
- Measured IMU throughput, image/IMU temporal synchronization, GNSS quality,
  storage throughput and thermal behaviour on the phone.
- A real UCP-to-COLMAP run or a real checkerboard calibration from the user's
  camera images.
- PDAL, Blender or dense COLMAP execution on a real urban capture dataset.

## Required validation on the Vivo V2109

1. Build and install this v0.8.0 source state (not the older APK).
2. Confirm installed `versionName=0.8.0` / `versionCode=2` and verify the merged
   manifest contains `android.permission.HIGH_SAMPLING_RATE_SENSORS`.
3. Start a session. The old 0 µs permission error must no longer occur. No
   runtime permission dialog for this normal permission is expected.
4. Capture a stationary diagnostic session, then a short walking session.
5. Export each package and check `sensors/sensor_status.json`,
   `tracking/tracking_status.json`, `metadata/frame_index.json` and
   `checksums.sha256` using the workstation import/analysis commands.
6. Confirm actual delivered rates and drop counts from native timestamps; do
   not infer the delivered rate from the requested 5,000 µs period.

## Deliberately not implemented yet

- Optical-flow/feature tracking and online visual odometry.
- Automatic keyframe selection based on measured baseline, overlap, parallax,
  image quality and novelty.
- Camera-to-IMU temporal offset/drift calibration. The supplied Vivo rear
  Camera2 timestamp source is `UNKNOWN`, so exposure timestamps are not assumed
  comparable to IMU elapsed-realtime timestamps.
- Camera-IMU extrinsic calibration, IMU noise/bias calibration and rolling
  shutter readout characterization.
- VIO/SLAM, loop closure, global bundle adjustment and metric trajectory
  reconstruction.
- Georeferencing against GNSS/PNOA with quantified uncertainty and independent
  ground control.
- Dense street-level multi-view reconstruction, facade segmentation,
  PNOA/mobile registration, terrain interpolation and validated vertical datum
  conversion.
- Production Android map viewer, incremental map activation and rollback UI.
- Game-ready texture baking/material generation and engine-side validation.

## Next recommended development order

1. Rebuild/install v0.8.0 and resolve any remaining physical-device regressions.
2. Collect one short real UCP session and validate the captured image/IMU/GNSS
   rates and tracking fallback/drop statistics.
3. Calibrate the rear camera for the exact JPEG mode and capture policy.
4. Run sparse COLMAP on 10–30 overlapping manual keyframes and evaluate
   registered-image fraction, track support, reprojection error and scale
   consistency.
5. Only after a reliable visual dataset exists, implement actual feature
   tracking/keyframe scoring and run a measured camera/IMU synchronization
   experiment before selecting VIO/SLAM.
6. Register a validated small street reconstruction with the PNOA reference;
   then expand to adjacent tiles and game-asset generation.
