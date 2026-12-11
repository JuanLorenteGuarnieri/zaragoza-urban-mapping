# UrbanCapture Android module — v0.3.0 development

Open this directory in Android Studio. The module targets SDK 35, min SDK 26,
and uses Kotlin/JVM 17.

## Present components

- `device/DeviceProfileProbe.kt`: enumerates Camera2 camera IDs, hardware
  levels, timestamp source, focal lengths, advertised JPEG/YUV/RAW sizes,
  advertised FPS ranges, exposure/sensitivity ranges and Android sensors.
- `MainActivity.kt`: generates the profile locally and exports it through the
  Storage Access Framework as `device_profile.json`.
- `ucp/UcpSessionWriter.kt`: creates UCP 0.1.0 directories/manifest, appends
  image payloads and raw IMU CSV samples, writes frame indexes, and closes a
  package with SHA-256 checksums.
- `sensors/AndroidSensorRecorder.kt`: records accelerometer and gyroscope
  `SensorEvent` values/timestamps without axis or unit conversion, and reports
  average delivered event rates after stopping.
- `capture/CaptureSessionController.kt`: synchronized, injectable lifecycle
  state machine for preflight, explicit degraded-sensor consent, ordered stream
  start/stop, finalization and incomplete-session failure handling. The actual
  Android backend still needs to be connected.
- `keyframes/KeyframeSelector.kt`: configurable quality gates and scoring with
  defaults aligned to the C++ policy. It consumes metrics; it does not yet
  derive optical flow, parallax, blur or overlap from camera frames.

## Current limitations

- There is no Camera2 preview or still-capture UI wired into the writer yet.
  The app currently launches the device profile screen only.
- GNSS acquisition and a GNSS CSV writer are not implemented.
- IMU data is stored as interim CSV. High-rate capture, storage throughput,
  dropped events and thermal load must be tested on the physical phone.
- UCP session recovery after process death is not implemented. A crash can
  leave an `incomplete` package; never relabel it as closed without validating
  all streams and timestamp domains.
- No Android SDK/Gradle toolchain was available when this source was authored.
  Build it in Android Studio before using it on a device.

## First device test

Install the debug build on the Vivo Y33s, grant camera permission, generate the
profile and export it. Check the observed camera IDs, `sensor_timestamp_source`,
JPEG output sizes and gyro/accelerometer inventory. The profile only reports
advertised capabilities; it does not prove that the camera can sustain a
particular image rate or that the IMU reaches its advertised rate under load.

Do not assume the largest advertised JPEG mode is the best capture mode.
Measure image quality, capture latency, dropped frames, storage speed, thermal
throttling and resulting photogrammetric feature coverage.
