# UrbanCapture Android module — 0.8.0 development

UrbanCapture is an offline Android recorder for UCP 0.2.0. It records full-size
manual JPEG keyframes, an optional low-resolution Camera2 YUV tracking stream,
IMU and GNSS observations. It does not yet run optical flow, automatic keyframe
selection or VIO/SLAM on the phone.

## Build and install

Build with Gradle 8.13, Android SDK 35 and Java/Kotlin 17 (or open this folder in
Android Studio):

```powershell
$env:ANDROID_HOME = "C:\Android\sdk"
Set-Content local.properties "sdk.dir=C:/Android/sdk"
.\gradlew.bat assembleDebug --no-daemon
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

The app has `versionName=0.8.0` and declares
`android.permission.HIGH_SAMPLING_RATE_SENSORS` in the merged app manifest.
This is a normal permission; Android grants it at install time. UrbanCapture
currently requests an explicit IMU period of at least 5,000 microseconds (a
200 Hz target ceiling), never `SENSOR_DELAY_FASTEST` (0 microseconds). On the
provided Vivo V2109 profile, accelerometer and gyroscope advertise a 5,000 µs
minimum interval. The requested interval is recorded separately from the
observed event rate; Android treats it as a hint, not a sustained-rate promise.

If the old message about a sampling rate of **0 microseconds** appears after
installing this source version, verify that the installed APK is actually
version 0.8.0 and inspect the merged manifest for
`android.permission.HIGH_SAMPLING_RATE_SENSORS`. Rebuild/reinstall the APK; do
not try to grant a normal permission from the runtime permission dialog.

## Capture implementation

- `device/DeviceProfileProbe.kt`: inventories Camera2 IDs, hardware levels,
  timestamp source, focal lengths, advertised JPEG/YUV/RAW sizes, FPS ranges,
  exposure/sensitivity ranges and Android sensors.
- `MainActivity.kt`: foreground-only UI for profile generation, start/stop,
  manual keyframe capture, interrupted-session recovery and verified ZIP export.
  Export is disabled while recording or transitioning; the session directory is
  pinned while the Storage Access Framework picker is open.
- `backend/AndroidCaptureBackend.kt`: preflight and lifecycle integration for
  Camera2, IMU, GNSS and UCP.
- `camera/CameraFrameSource.kt`: preview + manual JPEG keyframes and a best-effort
  simultaneous YUV_420_888 tracking stream. It tries a 640×480-class output at
  10 FPS where supported, bounds the pending queue, converts YUV to NV21 and
  stores compressed tracking JPEGs separately. If the camera HAL cannot
  configure preview + JPEG + YUV simultaneously, manual JPEG capture remains
  available and the fallback reason is written to `tracking/tracking_status.json`.
- `sensors/SensorRecorder.kt`: records calibrated and uncalibrated
  accelerometer/gyroscope streams with explicit sampling periods and native
  timestamps. The package records requested periods, delivered sample counts,
  measured rate, intervals, large gaps and out-of-order events.
- `location/AndroidGnssRecorder.kt`: optional GPS-provider locations with both
  elapsed-realtime and UTC timestamps, accuracy/uncertainty, speed/bearing and
  altitude-reference metadata.
- `ucp/UcpSessionWriter.kt`: UCP 0.2.0 writer, atomic image/index updates, CSV
  streams, frame metadata, checksums and explicit camera clock-domain semantics.
- `ucp/UcpSessionRecovery.kt`: recovers a session left in `recording` state as
  `incomplete`, removes abandoned atomic-write temporaries, truncates a partial
  final CSV row, recounts streams and rebuilds checksums without inventing an
  end timestamp.
- `capture/CaptureSessionController.kt`: testable state machine for preflight,
  explicit degraded-sensor consent, ordered stream start/stop and failure
  handling.

The low-resolution tracking stream is **only a sequence of images**. No feature
tracking, optical flow, parallax estimation, automatic keyframe selection or
VIO/SLAM is claimed in this release. The PC analyser derives tracking cadence
and drop statistics from the package; keyframe selection remains manual.

## Device-specific constraints

The supplied Vivo V2109 / Android 13 profile reports the rear camera timestamp
source as `UNKNOWN`. Camera2 exposure timestamps therefore remain a separate
clock domain from `SensorEvent.timestamp` and `Location.elapsedRealtimeNanos`.
Callback arrival time is stored for diagnostics, never substituted for exposure
time. Image-only COLMAP SfM is possible, but camera/IMU temporal fusion remains
blocked pending a synchronization experiment.

Camera2 support for a simultaneous preview + JPEG + YUV stream is a HAL/runtime
capability, not guaranteed by the advertised individual stream sizes. The app
falls back to manual JPEG capture if that combination fails. Sustained camera
rate, dropped frames, sensor cadence, thermal behaviour and GNSS accuracy must
still be measured on the physical Vivo.

## Verification

The JVM-testable Kotlin core is covered by `scripts/run_kotlin_core_tests.sh`.
The Android application itself must be built with a local Android SDK and then
installed on the Vivo for device regression; a repository test run does not
prove the physical Camera2 stream combination or permission behaviour.

See [`docs/25-android-field-capture.md`](../../../docs/25-android-field-capture.md)
and [`docs/27-v0-8-capture-reliability-and-colmap.md`](../../../docs/27-v0-8-capture-reliability-and-colmap.md).
