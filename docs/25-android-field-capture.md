# 25 — UrbanCapture field capture and UCP 0.2.0 validation

## First field objective

The first dataset should establish that a real walk can be captured without
missing or mislabelled data. Do not evaluate VIO or reconstruction quality yet.
The V2109's rear Camera2 timestamp source is reported as `unknown`, so the
camera's exposure clock is not yet aligned with the IMU/GNSS elapsed-realtime
clock. The first release is intentionally a manual, still-image recorder.

## Build and install on Windows 11

Build without Android Studio using Gradle 8.13 and Android SDK 35:

```powershell
$env:ANDROID_HOME = "C:\Android\sdk"
Set-Content apps\android\urban-capture\local.properties "sdk.dir=C:/Android/sdk"
cd apps\android\urban-capture
C:\Android\gradle-8.13\bin\gradle.bat assembleDebug --no-daemon
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

Alternatively open `apps/android/urban-capture` in Android Studio. The project
is configured for compile SDK 35, min SDK 26, Java/Kotlin 17.

The app stores data in its private application directory until exported. It
requests camera permission and fine/coarse location permission; GNSS remains
optional if precise permission is denied or GPS is disabled. Keep the app in the
foreground during capture. The screen is held awake while recording.

### Permission: HIGH_SAMPLING_RATE_SENSORS

If starting a capture session fails with:

```
Could not start recording: INCOMPLETE Capture start failed:
To use the sampling rate of 0 microseconds, app needs to declare the normal
permission HIGH_SAMPLING_RATE_SENSORS.
```

grant this normal permission on the device:

- Android Settings → Apps → UrbanCapture → Permissions → enable
  "High sampling rate sensors", **or**
- add `android.permission.HIGH_SAMPLING_RATE_SENSORS` to
  `AndroidManifest.xml` and rebuild.


## Recommended sequence

### A. Stationary sensor and storage check

1. Generate and export a fresh device profile after installing the current APK.
2. Start a session outdoors with a clear sky view where GNSS can acquire a fix.
3. Leave the phone stationary for about 60 seconds.
4. Capture 3–5 keyframes of a static scene, pausing between captures.
5. Stop normally and export the UCP ZIP.

This checks registration, clock monotonicity, first GNSS fix, image/index
consistency and package finalization without significant camera motion.

### B. Controlled walking segment

1. Choose a short, textured block face with visible corners, doors and windows.
2. Walk slowly and keep the phone at approximately constant height and
   orientation.
3. Capture overlapping views at regular short intervals; start around 0.5–1 m
   of translation between stills as an experiment, not as a universal threshold.
4. Include turns and both sides of the street if accessible. Do not walk into
   traffic or obstruct other people to collect data.
5. Stop normally and export the session.

The image baseline should later be adjusted from actual COLMAP matching and
reprojection results. The app does not currently enforce overlap or blur
quality, and does not automatically trigger at this spacing.

### C. GNSS observation

Use an open-sky starting/stopping area and include stationary intervals. Urban
canyons and building multipath may make smartphone GNSS poor; retain the
reported uncertainty and never treat the trajectory as survey control. Keep
GNSS fixes as aiding observations only.

## Export and workstation validation

Use **Export UCP session ZIP**. Copy the archive to the workstation and use
the safe importer (no manual extraction required):

```powershell
python scripts\urban_mapper.py import-session-zip `
  .\data\incoming\session_export.zip `
  .\data\raw\session_export
python scripts\urban_mapper.py validate-session .\data\raw\session_export
python scripts\urban_mapper.py inspect-session .\data\raw\session_export
```

The importer stages extraction, rejects unsafe ZIP paths/symlinks/duplicate
entries/encrypted entries and enforces archive-size limits. It publishes the
session directory only if the UCP validator reports no errors. An interrupted
session may still be imported for diagnosis, but remains `incomplete`.

For a device-profile report:

```powershell
python scripts\audit_device_profile.py .\data\raw\urban_capture_device_profile.json `
  --output .\data\processed\device_profile_audit.json
```

Expected properties for the supplied V2109:

- camera frames use `camera_timestamp_source=unknown`,
  `clock_domain=camera2_unknown:0`, and
  `elapsed_realtime_comparable=false`;
- IMU rows use
  `android_sensor_event_elapsed_realtime_ns`;
- GNSS rows use `android_elapsed_realtime_ns` and identify ellipsoidal altitude
  when supplied;
- the validator may warn that camera timestamps cannot yet be fused directly
  with IMU/GNSS timestamps. This is expected, not a failed session.

A normal session should have `status=closed`, an indexed image for each frame,
matching per-frame SHA-256 values and a complete `checksums.sha256` inventory.
An interrupted session should remain `incomplete`; export it for diagnosis, but
do not use it as a finalized capture without reviewing the validator warnings.

## Acceptance checks for the first device session

- Camera timestamps are positive and strictly increasing within camera 0.
- Every indexed image exists, decodes as JPEG and matches its SHA-256.
- Image dimensions match the actual selected output size, which may be lower
  than the maximum advertised mode if stream fallback was required.
- `capture_result_available` is true for normal captures; investigate false
  records because exposure/ISO/focus metadata could not be paired.
- The IMU CSV contains monotonically increasing timestamps per physical sensor
  stream and a measured average event rate. Inspect interval distributions,
  not just the mean, before VIO.
- GNSS is present only when fixes were actually delivered; inspect horizontal
  and vertical accuracy, altitude reference and mock flags.
- Session finalization verifies all package hashes.

## Explicit non-goals of this first field version

No video/tracking frame stream, optical flow, image-quality estimation,
automatic keyframe selection, temporal camera/IMU calibration, camera-IMU
extrinsics, VIO, loop closure, map registration or 3D reconstruction is yet
provided by the Android app. These follow only after capture quality and clock
behaviour have been measured.
