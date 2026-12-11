# 17 — Android UrbanCapture components

## Current implementation boundary

The Android app now wires a foreground-only offline capture session through
`MainActivity`, `CaptureSessionController` and `AndroidCaptureBackend`:

1. Camera and storage preflight, with calibrated or uncalibrated accel/gyro
   accepted as the essential IMU pair.
2. A fresh device profile is written into `calibration/device_info.json`.
3. Accelerometer/gyroscope callbacks are recorded before camera acquisition.
4. GPS-provider locations are recorded when precise-location permission and the
   GPS provider are available. GNSS is optional; its absence is explicit.
5. Camera2 preview + manual JPEG keyframes are configured together with an
   optional YUV_420_888 tracking output. The app searches supported stream
   combinations and falls back to JPEG-only capture if the HAL rejects the
   concurrent outputs.
6. The YUV callback converts frames to NV21 and places them in a bounded queue
   for JPEG encoding and UCP persistence. The initial target is 10 FPS at a
   640×480-class size, subject to device support and actual delivered cadence.
7. On stop, camera callbacks and image writes are drained, tracking counters
   are persisted, sensor streams are stopped, UCP metadata is finalized and
   package hashes are verified.
8. The UCP session can be exported through Android's Storage Access Framework;
   export is disabled while a capture lifecycle transition or recording is active.

The tracking output is a **raw image sequence**, not optical flow, feature
tracking, camera-motion estimation or automatic keyframe selection. Do not
treat it as a VIO/SLAM capture application yet.

## Device profile

`DeviceProfileProbe` inventories advertised Camera2 and SensorManager
capabilities. It now normalizes Camera2 timestamp sources to `realtime`,
`unknown`, or `unreported`, and names uncalibrated accelerometer/gyroscope
sensors explicitly. The report remains a capability inventory, not a
performance measurement.

For the supplied Vivo V2109 report, the rear Camera2 device is camera `0`,
hardware level `FULL`, with 4080 × 3060 active array and maximum advertised
JPEG of 4080 × 3060. Its timestamp source is `unknown`. The reported physical
accelerometer and gyroscope advertise a 5000 µs minimum delay (nominal 200 Hz
from that advertised minimum), and uncalibrated variants are also listed.
These are reported capabilities only; sustained capture/event rates must be
measured from the exported session.

Run the workstation audit on a profile exported from the app:

```bash
python scripts/audit_device_profile.py urban_capture_device_profile.json \
  --output device_profile_audit.json
```

## Camera2 timestamp semantics

The app stores `CaptureResult.SENSOR_TIMESTAMP` as `camera_timestamp_ns`. The
same capture timestamp is expected in the matching `ImageReader` image. The
field is the start of exposure of the first row, not callback arrival time.

- `REALTIME`: the camera timestamp uses the same timebase as
  `SystemClock.elapsedRealtimeNanos()` and may be compared with IMU/GNSS
  elapsed-realtime timestamps, subject to normal measurement validation.
- `UNKNOWN`: it is monotonic within that camera, but its epoch is unspecified
  and it is not guaranteed comparable with accelerometer/gyroscope timestamps.
  The app stores it as `camera2_unknown:<cameraId>` and sets
  `elapsed_realtime_comparable=false`.

The frame index separately stores `image_callback_elapsed_realtime_ns`. This
is a callback-arrival observation, **not** the exposure time and not a valid
replacement for camera/IMU synchronization. For the supplied V2109 report,
temporal camera-to-IMU fusion must remain disabled until a separate offset and
drift experiment establishes a defensible mapping.

## Camera capture policy

- Use the rear-facing camera.
- Combine normal-rate JPEG outputs with `getHighResolutionOutputSizes(JPEG)`;
  try the largest high-resolution still sizes first, then regular JPEG modes,
  and fall back if the preview + JPEG stream combination cannot be configured.
  High-resolution still modes may have lower throughput and are appropriate for
  manually triggered keyframes rather than a continuous image stream.
- Preview is selected from advertised `SurfaceTexture` sizes no larger than
  1280 × 960 where available.
- The JPEG pixels are stored in sensor-native orientation with
  `jpeg_orientation_degrees=0`; sensor orientation is stored separately.
- Exposure time, ISO, focus distance, focal length, autofocus/auto-exposure
  states, crop region and capture-result availability are included in the frame index.
- The image index keeps high-resolution keyframes separate from low-resolution
  `tracking` frames, and is sorted by native Camera2 exposure timestamp before
  finalization.
- A single still capture is in flight at a time. Capture is refused below a
  128 MiB internal-storage reserve. The 512 MiB preflight requirement is only a
  start threshold, not a guarantee of how many frames fit.

The current stream fallback is a practical compatibility measure, not proof
that the device maintains a stable throughput or thermal envelope at any size.

## IMU recorder

`AndroidSensorRecorder` subscribes to available calibrated and uncalibrated
accelerometer/gyroscope variants using an explicit sampling period. The current
policy requests no faster than 5,000 µs (200 Hz target ceiling) and never uses
`SENSOR_DELAY_FASTEST`/0 µs. The app manifest declares
`HIGH_SAMPLING_RATE_SENSORS` as a normal permission. It preserves:

- `SensorEvent.timestamp` in nanoseconds;
- raw axes and native Android units (m/s² for accelerometer, rad/s for gyro);
- per-sample accuracy status;
- the three bias estimates for uncalibrated streams;
- hardware name/vendor/version, hardware minimum delay, requested sampling
  period, measured delivery rate, sample count, timestamp span, interval
  statistics, large gaps and out-of-order counts in `sensor_status.json`.

The requested sampling interval is a hint, not a guarantee of sustained rate.
The Vivo profile advertises 5,000 µs; a real session must measure actual rates.

At least one accelerometer and one gyroscope stream (calibrated or
uncalibrated) must register successfully. Advertised `min_delay_us` is not a
measured sample period. The app does not resample or interpolate IMU data.

## GNSS recorder

`AndroidGnssRecorder` uses `LocationManager.GPS_PROVIDER` when
`ACCESS_FINE_LOCATION` is granted and GPS is enabled. It preserves both
`Location.elapsedRealtimeNanos` and UTC `Location.time`, as well as coordinates,
altitude, horizontal/vertical accuracy, speed, bearing, available accuracy
estimates, mock-location flag and elapsed-realtime timestamp uncertainty when
the API provides it.

Android `Location.getAltitude()` is above the WGS84 reference ellipsoid. It is
not directly compatible with PNOA orthometric heights. The UCP labels this
explicitly and applies no vertical transformation. See the Android Location
API reference and project coordinate/time model.

## UCP 0.2.0 writer and recovery

The Android writer emits UCP 0.2.0 and keeps camera time separate from
elapsed-realtime sensor streams. Frame images are atomically written and
indexed with SHA-256. IMU and GNSS are append-only CSV streams with explicit
clock-domain columns. The checksum inventory covers each regular session file
except itself.

On app startup, `UcpSessionRecovery` scans app-private session directories. A
session left in `recording` state is changed to `incomplete`, stream counts are
recomputed from committed files, and a fresh checksum inventory is written.
It never invents an end timestamp, changes the session to `closed`, or claims
that capture ended cleanly. The newest local session is offered for export.

## Pure Kotlin components and validation boundary

`CaptureSessionController`, `CameraTimestampPolicy` and `KeyframeSelector`
contain platform-independent logic that can be compiled with the repository's
Kotlin test harness:

```bash
bash scripts/run_kotlin_core_tests.sh
```

The Android components themselves require an Android SDK build and must be
run on the Vivo device. The APK compiles cleanly with Gradle 8.13 + Android
SDK 35 (no Android Studio required):

```powershell
$env:ANDROID_HOME = "C:\Android\sdk"
cd apps\android\urban-capture
Set-Content local.properties "sdk.dir=C:/Android/sdk"
C:\Android\gradle-8.13\bin\gradle.bat assembleDebug --no-daemon
```

The output is at
`app\build\outputs\apk\debug\app-debug.apk`. Install on the Vivo V2109:

```powershell
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

This environment has no configured Android SDK, so the v0.8.0 Android
application source has not been rebuilt into an APK here. The pure Kotlin core
harness is tested, but Android API compilation and device-level behaviour —
Camera2 stream combinations, permission behaviour, GNSS fixes, sustained event
rates or thermal stability — require a local Android SDK build and a physical
Vivo regression run.
