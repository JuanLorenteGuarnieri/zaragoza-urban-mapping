# 27 — v0.8.0 capture reliability, calibration and UCP → COLMAP

## Scope

v0.8.0 closes the first capture reliability issues and creates a reproducible
bridge from a finalized Urban Capture Package (UCP 0.2.0) to a sparse COLMAP
reconstruction workspace. It does **not** implement VIO/SLAM, optical flow,
automatic keyframe selection, camera/IMU synchronization or georeferencing.

## 1. Fix for `SENSOR_DELAY_FASTEST` / 0 µs

The previous recorder registered each Android sensor using
`SensorManager.SENSOR_DELAY_FASTEST`. Android defines that constant as a
sampling period of 0 microseconds. On recent Android versions, requesting a
rate above the normal 200 Hz limit requires the normal permission
`android.permission.HIGH_SAMPLING_RATE_SENSORS`; the framework may reject the
registration if the permission is absent.

UrbanCapture 0.8.0 changes the policy:

```kotlin
val requestedPeriodUs = maxOf(5_000, sensor.minDelay.takeIf { it > 0 } ?: 5_000)
sensorManager.registerListener(this, sensor, requestedPeriodUs, 0, handler)
```

The manifest also declares `android.permission.HIGH_SAMPLING_RATE_SENSORS`.
It is a normal install-time permission, not a dangerous permission that should
be requested using the runtime permission dialog. The current policy does not
attempt rates above 200 Hz, even though the permission is declared for explicit
future policy changes.

For the supplied Vivo V2109 profile, accelerometer and gyroscope report
`min_delay_us=5000`, so the requested interval is 5,000 µs (200 Hz nominal
request). Android documents the period as a hint: actual event cadence must be
measured from `SensorEvent.timestamp`. UCP records the hardware minimum,
requested interval, measured mean rate, sample count, timestamp span, interval
statistics, large gaps and out-of-order sample count separately.

The profile's 5,000 µs value is an advertised capability, not evidence that the
phone will deliver a sustained 200 Hz stream under camera and storage load.

## 2. Capture/export lifecycle hardening

- Session export is disabled while preparing, ready, recording, stopping or
  validating a capture.
- The selected UCP directory is frozen before opening the Android document
  picker. A new capture cannot replace it while the picker is open.
- Export accepts only a closed or recovered-incomplete package.
- The complete SHA-256 inventory is checked before ZIP creation and checked
  again immediately before reading files into the archive.
- The inventory must match all regular files; missing, additional, temporary,
  symbolic-link and traversal paths are rejected.
- ZIP entries are emitted in deterministic relative-path order.

An `incomplete` package remains explicitly incomplete; passing validation does
not turn it into a finalized capture.

## 3. Image metadata and tracking stream

Each indexed high-resolution JPEG can retain its paired Camera2
`TotalCaptureResult`: exposure time, ISO, focus distance, focal length,
autofocus mode/state, auto-exposure state and crop region. Callback arrival time
is kept as a separate elapsed-realtime diagnostic timestamp.

Where supported by the camera HAL, the app configures preview + JPEG still +
YUV_420_888 tracking outputs. The initial request is approximately 640×480 at
10 FPS. The YUV callback converts the image to NV21, then a bounded writer queue
compresses it to a JPEG under `frames/tracking/`. The queue is capped at three
pending frames. Back-pressure is recorded as dropped frames rather than
allowing unbounded memory growth.

This path is best-effort. The app searches stream combinations and tries a
JPEG-only fallback if the concurrent YUV/JPEG/preview combination is rejected.
The fallback reason, selected dimensions, requested FPS, recorded frames,
dropped frames and throttled frames are stored in
`tracking/tracking_status.json`.

The tracking stream is **not** a tracker. It does not calculate optical flow,
visual features, blur, overlap, parallax, baseline or automatic keyframe
selection. High-resolution stills remain the preferred COLMAP input. Tracking
images should not be mixed with stills in a single camera model unless their
resolution, crop and pixel geometry are proven identical.

## 4. Camera intrinsics calibration

Install optional dependencies:

```powershell
python -m pip install -r requirements-calibration.txt
```

Capture at least 10, preferably 15–25, images of a printed checkerboard using
the exact rear camera, resolution, crop/zoom and focus policy that will be used
for the mapping session. The default target has 9×6 **inner corners**. Measure
the physical square size; 25 mm is only an example and must match the printed
board. Vary board position, tilt, distance and edge coverage; avoid blur and
partial occlusion. Do not mix resolutions, camera IDs, lenses, zoom levels or
image rotations in one calibration set.

```powershell
python scripts\calibrate_camera.py `
  .\calibration_inputs\vivo_back_4080x3060 `
  .\calibration_output\vivo_back_4080x3060.json `
  --camera-id 0 --columns 9 --rows 6 --square-size-mm 25 --minimum-views 10
```

The output is an external, versioned JSON file. It includes the camera ID,
image dimensions, OpenCV intrinsics and distortion, RMS and per-view
reprojection errors, accepted/rejected image names and warnings. The CLI refuses
to overwrite an existing calibration. Keep the calibration separate from a
finalized UCP so UCP checksums remain immutable.

The calibration is valid only for the camera mode/resolution and crop geometry
used to collect it. Check the RMS and individual view errors; a low aggregate
RMS does not guarantee every lens region is calibrated well. A production
calibration should also compare repeated sessions and focus conditions.

## 5. UCP → COLMAP sparse-SfM bridge

First import and analyze the exported ZIP:

```powershell
python scripts\urban_mapper.py import-session-zip `
  .\data\incoming\walk.zip .\data\raw\walk_001
python scripts\urban_mapper.py validate-session .\data\raw\walk_001 --json
python scripts\urban_mapper.py analyze-session `
  .\data\raw\walk_001 --output .\data\processed\walk_001_analysis.json
```

Prepare a COLMAP workspace using manual high-resolution keyframes only:

```powershell
python scripts\urban_mapper.py colmap-from-session `
  .\data\raw\walk_001 .\data\processed\walk_001\colmap --dry-run
```

If a measured calibration exists, supply it explicitly:

```powershell
python scripts\urban_mapper.py colmap-from-session `
  .\data\raw\walk_001 .\data\processed\walk_001\colmap `
  --calibration .\calibration_output\vivo_back_4080x3060.json --dry-run
```

The bridge requires at least three distinct valid frames, checks the UCP
integrity, camera ID, JPEG payload hashes, resolution, orientation and crop
consistency, and copies selected images into a separate workspace. It writes:

- `images/`: copies of the input keyframes;
- `frame_mapping.csv`: COLMAP image names mapped back to original UCP frame IDs,
  paths and timestamps;
- `colmap_plan.json`: exact external COLMAP command plan;
- `colmap_bridge_report.json`: calibration source/status, warnings and execution
  information.

Review the plan first. Then rerun the same command **without** `--dry-run` to
execute COLMAP. Install COLMAP separately and make sure `colmap` is on `PATH`.
`--dense` adds PatchMatch stereo, fusion and Poisson meshing and requires a
CUDA-enabled COLMAP build. The initial sparse run is the recommended first
experiment.

When `--dense` is used, COLMAP runs these steps in order:
feature_extractor, sequential/exhaustive_matcher, mapper (sparse SfM),
image_undistorter, patch_match_stereo (depth + normal maps),
stereo_fusion (fused dense point cloud) and poisson_mesher (mesh).
See `docs/21-colmap-workflow.md` for step-by-step details, the COLMAP 4.2.1
Windows quirks (crash-on-exit with non-empty output file, renamed GPU options,
PLY-vs-TXT output), sparse model visualization (points-only PLY), and dense
mesh output (`dense/meshed-poisson.ply`).

The device-profile focal length and physical sensor dimensions may seed COLMAP
when no measured calibration is supplied, but are explicitly labelled as an
approximate initialization. They are not a measured calibration. Without an
external measured calibration, COLMAP can optimize its own camera model; this
is not equivalent to a separately validated camera calibration.

Sparse SfM returns a relative model with arbitrary scale. This bridge does not
apply GNSS, PNOA, map constraints, camera/IMU alignment or metric
georeferencing. A successful COLMAP model is not yet a city-coordinate result.

## Working with COLMAP outputs

### Sparse model visualization

The sparse model in `sparse/0/` is stored as binary files
(`cameras.bin`, `images.bin`, `points3D.bin`) and has arbitrary scale with no
georeferencing — do not assign EPSG:25830 to it. `model_converter --output_type
PLY` exports camera frustums as triangles in addition to points; use
`docs/21-colmap-workflow.md` to produce a points-only PLY (`0_points_only.ply`)
for MeshLab/CloudCompare/Blender, or `--output_type TXT` for text inspection.

### Dense mesh

With `--dense`, the final output is `dense/meshed-poisson.ply`, a triangular
mesh reconstructed from the fused dense point cloud via Poisson meshing. Open it
in MeshLab/CloudCompare/Blender or prepare it as a game-ready GLB with the
pipeline in `docs/22-game-asset-preparation.md`.

## 6. Vivo-specific temporal constraint

The supplied Vivo V2109 profile reports rear-camera
`SENSOR_INFO_TIMESTAMP_SOURCE=UNKNOWN`. UCP therefore retains Camera2 exposure
timestamps in `camera2_unknown:0` and Android sensor/GNSS time in their own
elapsed-realtime domains. Callback-arrival timestamps are not exposure
measurements and must not be used to fake a camera/IMU clock transform.

Image-only COLMAP does not require aligned IMU timestamps. VIO, IMU-assisted
bundle adjustment and direct camera/IMU fusion remain blocked until a dedicated
experiment establishes an offset/drift model with uncertainty or a trustworthy
common camera clock is demonstrated.

## 7. First real-device validation dataset

After building/installing v0.8.0:

1. Generate a new device profile and confirm the installed APK reports 0.8.0.
2. Start a 60–90 second stationary capture. Do not move the phone. This tests
   session start, camera output configuration and IMU/GNSS delivery.
3. Capture 3–5 manual JPEG keyframes of a static scene, pausing between them.
4. Stop normally and export the UCP ZIP.
5. Run import, validation and analysis on the workstation.
6. Perform a separate 2–5 minute slow walk beside a textured facade. Capture
   10–20 overlapping manual stills with different viewpoints; allow the
   low-resolution tracking output to run if configured. Stop normally and
   export a second UCP.
7. Analyze the walk, inspect image-quality candidates and prepare COLMAP in
   `--dry-run` mode. Review the report before running reconstruction.

Inspect these files in the exported package:

- `sensors/sensor_status.json`: requested period, delivered rate, counts,
  timestamp span, mean/min/max intervals, gap and out-of-order counts for
  calibrated and uncalibrated accel/gyro streams;
- `frames/` and `metadata/frame_index.json`: actual still/tracking image
  dimensions, Camera2 timestamps, `SENSOR_INFO_TIMESTAMP_SOURCE`, exposure,
  ISO, focus, focal length and crop metadata;
- `tracking/tracking_status.json`: whether simultaneous YUV tracking configured,
  requested FPS, recorded count, dropped count and throttling count;
- `sensors/gnss.csv`: actual fix delivery, elapsed-realtime timestamps, reported
  horizontal/vertical accuracy and altitude reference;
- `checksums.sha256`: package-level integrity inventory.

The first dataset is accepted only when UCP validation passes, indexed JPEGs
match their dimensions and hashes, the app reports successful finalization,
IMU timestamps are monotonic per sensor, observed rates are measured rather
than assumed, tracking fallback/drop counts are explicit, and the camera time
source is accurately labelled. It is not accepted as VIO-ready merely because
it contains both images and IMU rows.

## 8. Outstanding gates after v0.8.0

- Physical APK build/install and Vivo regression.
- Sustained camera+tracking+IMU throughput, queue drops, thermal and storage
  behaviour.
- Empirical checkerboard intrinsics and focus/crop stability.
- Temporal camera/IMU offset/drift with uncertainty for the camera's UNKNOWN
  timestamp source.
- Camera-to-IMU extrinsics and IMU noise/bias calibration.
- Feature tracking, optical flow, adaptive keyframe selection and VIO baseline.
- COLMAP run on the first real device session, with sufficient overlap and
  independently assessed reprojection/geometry.
- PNOA/mobile registration, terrain interpolation and metric checks.
