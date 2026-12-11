# UrbanCapture Android module — 0.7.0 development

Build without Android Studio using Gradle 8.13 and Android SDK 35 (min SDK 26,
Java/Kotlin 17):

```powershell
$env:ANDROID_HOME = "C:\Android\sdk"
Set-Content local.properties "sdk.dir=C:/Android/sdk"
C:\Android\gradle-8.13\bin\gradle.bat assembleDebug --no-daemon
```

Alternatively open this directory in Android Studio. The module targets compile
SDK 35, min SDK 26, and Java/Kotlin 17.

Permission note: if starting a capture session fails with
`HIGH_SAMPLING_RATE_SENSORS` missing, grant it in Android Settings → Apps →
UrbanCapture → Permissions, or add it to `AndroidManifest.xml` and rebuild.

## Implemented capture workflow

- `device/DeviceProfileProbe.kt`: inventories Camera2 IDs, hardware levels,
  timestamp source, focal lengths, advertised JPEG/YUV/RAW sizes, FPS ranges,
  exposure/sensitivity ranges and Android sensors.
- `MainActivity.kt`: foreground-only UI for profile generation, start/stop,
  manual keyframe capture, interrupted-session recovery and ZIP export through
  the Storage Access Framework.
- `backend/AndroidCaptureBackend.kt`: preflight and lifecycle integration for
  Camera2, IMU, GNSS and UCP.
- `camera/CameraFrameSource.kt`: Camera2 preview plus manual JPEG still capture;
  stream-size fallback, capture-result/image pairing, storage reserve, persisted
  frame indexing and orderly capture draining.
- `sensors/SensorRecorder.kt`: records calibrated and uncalibrated accelerometer
  and gyroscope streams at the fastest requested rate, preserving native
  timestamps, values, units, accuracy and uncalibrated bias estimates.
- `location/AndroidGnssRecorder.kt`: optional GPS-provider locations with both
  elapsed-realtime and UTC timestamps, accuracy/uncertainty, speed/bearing and
  altitude-reference metadata.
- `ucp/UcpSessionWriter.kt`: UCP 0.2.0 writer, atomic JPEG/index updates, CSV
  streams, checksums and explicit camera clock-domain semantics.
- `ucp/UcpSessionRecovery.kt`: recovers a session left in `recording` state as
  `incomplete`, removes abandoned atomic-write temporaries, truncates a partial
  final CSV row, recounts streams and rebuilds checksums without inventing an
  end timestamp.
- `capture/CaptureSessionController.kt`: testable state machine for preflight,
  explicit degraded-sensor consent, ordered stream start/stop and failure
  handling.

## Known limits

This app records **manual still keyframes**, not continuous tracking video. It
does not calculate image blur, overlap or parallax, and does not run VIO/SLAM.
The supplied Vivo V2109 profile reports `SENSOR_INFO_TIMESTAMP_SOURCE=UNKNOWN`
for its rear camera, so the Camera2 exposure clock is not assumed to be aligned
with `SensorEvent.timestamp` or `Location.elapsedRealtimeNanos`.

APK compilation has been verified with Gradle 8.13 + Android SDK 35, but
device-level behaviour — Camera2 stream combinations, permission behaviour,
GNSS fixes, sustained event rates or thermal stability — still requires a
physical-device regression run on the Vivo V2109 against the latest source
state.

## Build

```powershell
$env:ANDROID_HOME = "C:\Android\sdk"
Set-Content local.properties "sdk.dir=C:/Android/sdk"
C:\Android\gradle-8.13\bin\gradle.bat assembleDebug --no-daemon
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

Use the workflow in [`docs/25-android-field-capture.md`](../../../docs/25-android-field-capture.md)
for the stationary and walking tests, and import the exported archive on the
workstation with `python scripts/urban_mapper.py import-session-zip`.
