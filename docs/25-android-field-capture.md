# 25 — UrbanCapture field capture and UCP 0.2.0 validation (v0.8.0)

## First field objective

The first dataset should establish that a real walk can be captured without
missing or mislabelled data. Do not evaluate VIO or reconstruction quality yet.
The supplied V2109 rear Camera2 timestamp source is `unknown`, so the camera's
exposure clock is not yet aligned with the IMU/GNSS elapsed-realtime clock.

Version 0.8.0 records manual high-resolution JPEG keyframes and attempts a
separate low-resolution YUV-derived tracking-image stream. The latter is a
sequence of images only; optical flow and automatic keyframe selection are not
implemented.

## Build and install on Windows 11

Build with Gradle 8.13, Android SDK 35 and Java/Kotlin 17:

```powershell
$env:ANDROID_HOME = "C:\Android\sdk"
Set-Content apps\android\urban-capture\local.properties "sdk.dir=C:/Android/sdk"
cd apps\android\urban-capture
.\gradlew.bat assembleDebug --no-daemon
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

Alternatively open `apps/android/urban-capture` in Android Studio. Check the
installed app version is `0.8.0` before collecting data.

## IMU sampling error from the previous release

The previous release used `SensorManager.SENSOR_DELAY_FASTEST`, which is a
sampling period of 0 µs. The v0.8.0 source no longer uses that constant. It
requests an explicit interval no faster than 5,000 µs (200 Hz target ceiling)
and declares `android.permission.HIGH_SAMPLING_RATE_SENSORS` in the manifest.
This permission is normal/install-time, not a user-granted dangerous runtime
permission. Do not try to solve the old message by requesting it from the
runtime permission dialog.

If the exact old error still appears:

1. Confirm the installed package version is 0.8.0, not an older APK.
2. Rebuild and reinstall the current source.
3. In Android Studio, inspect the merged manifest for
   `android.permission.HIGH_SAMPLING_RATE_SENSORS`.
4. Search the source for `SENSOR_DELAY_FASTEST`; there should be no active
   registration using the 0 µs constant.

The Vivo profile reports 5,000 µs minimum delays for the accel/gyro sensors.
That value is a hardware advertisement; the actual event rate must be measured
from the timestamps and written to `sensor_status.json`.

## Recommended sequence

### A. Stationary sensor and storage check

1. Generate and export a fresh device profile after installing v0.8.0.
2. Start a session outdoors with a clear sky view where GNSS can acquire a fix.
3. Leave the phone stationary for about 60–90 seconds.
4. Capture 3–5 full-resolution keyframes of a static scene, pausing between
   captures.
5. Stop normally and export the UCP ZIP.

This checks the capture start path, still and optional tracking stream setup,
first GNSS fix, sensor event rates, clock monotonicity, image/index consistency
and package finalization without significant camera motion.

### B. Controlled walking segment

1. Choose a short, textured block face with visible corners, doors and windows.
2. Walk slowly and keep the phone at approximately constant height and
   orientation.
3. Capture 10–20 manual still keyframes from overlapping viewpoints. Start
   around 0.5–1 m of translation between views as an experiment, not as a
   universal threshold.
4. Include changes in viewpoint and distance; avoid capturing only a pure
   rotation or repeated images from one position.
5. Let the low-resolution tracking stream run if `tracking_status.json` reports
   it configured.
6. Stop normally and export the UCP ZIP.

The image baseline should later be adjusted from actual COLMAP matching and
reprojection results. The app does not yet enforce overlap, blur or parallax,
and does not automatically trigger high-resolution keyframes.

### C. GNSS observation

Use an open-sky starting/stopping area and include stationary intervals. Urban
canyons and building multipath may make smartphone GNSS poor; retain the
reported uncertainty and never treat the trajectory as survey control. Keep
GNSS fixes as aiding observations only.

## Export and workstation validation

Use **Export UCP session ZIP** after the capture has stopped and finalized. The
app refuses to export an active session and verifies the whole checksum
inventory before creating the ZIP. Copy the archive to the workstation and
use the safe importer:

```powershell
python scripts\urban_mapper.py import-session-zip `
  .\data\incoming\session_export.zip `
  .\data\raw\session_export
python scripts\urban_mapper.py validate-session .\data\raw\session_export --json
python scripts\urban_mapper.py analyze-session `
  .\data\raw\session_export --output .\data\processed\session_export_analysis.json
```

The importer stages extraction, rejects unsafe ZIP paths/symlinks/duplicate
entries/encrypted entries and enforces archive-size limits. It publishes the
session directory only if the UCP validator reports no errors. An interrupted
session may still be imported for diagnosis, but remains `incomplete`.

### Inspect these outputs

- `sensors/sensor_status.json`: requested IMU period, observed measured rate,
  sample counts, timestamp range, intervals, large gaps and out-of-order counts.
- `metadata/frame_index.json`: camera timestamp source, timestamp domain,
  dimensions, capture-result availability, exposure/ISO/focus/focal length and
  crop region for each high-resolution keyframe.
- `tracking/tracking_status.json`: whether YUV tracking was configured and its
  dimensions, requested FPS, recorded, dropped and throttled frame counts.
- `frames/tracking/`: lower-resolution tracking JPEGs, if the Camera2 HAL
  accepted the simultaneous stream configuration.
- `sensors/gnss.csv`: real fix count, accuracy, mock flag, provider and altitude
  reference.
- `checksums.sha256`: the SHA-256 inventory covering all package files except
  the checksum file itself.

For a device-profile report:

```powershell
python scripts\audit_device_profile.py `
  .\data\raw\urban_capture_device_profile.json `
  --output .\data\processed\device_profile_audit.json
```

Expected properties for the supplied V2109:

- Camera frames use `camera_timestamp_source=unknown`,
  `clock_domain=camera2_unknown:0` and `elapsed_realtime_comparable=false`.
- IMU rows use `android_sensor_event_elapsed_realtime_ns`.
- GNSS rows use `android_elapsed_realtime_ns` and identify ellipsoidal altitude
  when supplied.
- The report blocks camera/IMU timestamp fusion for the `UNKNOWN` camera clock.
  This is expected, not a failed session.

## COLMAP smoke test

After the UCP passes validation and analysis, prepare a sparse SfM workspace
from high-resolution keyframes:

```powershell
python scripts\urban_mapper.py colmap-from-session `
  .\data\raw\session_export `
  .\data\processed\session_export\colmap --dry-run
```

For a measured checkerboard calibration, see
[`docs/27-v0-8-capture-reliability-and-colmap.md`](27-v0-8-capture-reliability-and-colmap.md).
The calibration camera ID and image dimensions must match the UCP exactly.
Install the COLMAP executable separately. Sparse SfM is image-only and has
arbitrary scale; it does not fuse IMU/GNSS or georeference the result.

## Acceptance checks for the first device session

- Capture starts without the old `SENSOR_DELAY_FASTEST` / 0 µs permission error.
- The exported package is `closed`, or explicitly `incomplete` if interrupted.
- Camera timestamps are positive and strictly increasing within the camera
  stream; JPEG dimensions and per-image hashes match the package index.
- The IMU CSV contains monotonic timestamps per sensor stream; requested period
  and delivered rate are both visible and not confused with one another.
- GNSS is present only when fixes were actually delivered; inspect reported
  accuracy, altitude reference and mock flags.
- Tracking status records either a successful stream with counts/drops, or a
  clear fallback reason. A configured stream with zero frames must be reviewed.
- Export inventory matches every file and ZIP import/validation succeeds.
- COLMAP workspace preparation checks camera ID, resolution, crop, orientation
  and image hashes before making a plan.

## Explicit non-goals of v0.8.0

No optical flow, feature tracker, automatic keyframe selector, temporal
camera/IMU calibration, camera-IMU extrinsics, VIO, loop closure, map
registration or metric 3D reconstruction is yet provided by the Android app.
The low-resolution tracking stream is only recorded imagery for future work.
