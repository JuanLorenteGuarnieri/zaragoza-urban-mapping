# 17 — Android device profile and capture components

## Device profile

The launch screen enumerates the capabilities exposed through Camera2 and
SensorManager and exports a JSON report. It records advertised output
resolutions, high-resolution JPEG outputs, FPS ranges, focal lengths, physical
sensor size, active array, exposure/sensitivity ranges, timestamp source and
sensor metadata. This is a hardware inventory, not a performance benchmark.

The key field for temporal fusion is `sensor_timestamp_source`:

- `realtime_elapsed_realtime_domain`: Camera2 reports the REALTIME source; its
  timestamp is intended to share the `elapsedRealtimeNanos()` clock domain.
- `unknown`: do not assume camera timestamps can be directly compared with
  Android sensor timestamps. Preserve the camera clock domain as separate and
  estimate offset/drift only through a measured synchronization procedure.

The report does not measure rolling-shutter readout time, lens distortion,
calibration accuracy, thermal throttling or long-run frame delivery. Those are
separate experiments.

## UCP writer

`UcpSessionWriter` writes the current development contract:

- one manifest and versioned frame index;
- original image payloads under `frames/tracking/` or `frames/keyframes/`;
- raw accelerometer/gyroscope values in `sensors/imu.csv`;
- sensor availability metadata;
- per-frame SHA-256 hashes and a package-level `checksums.sha256` inventory.

The checksum inventory includes every regular session file except itself. The
writer syncs image files and the IMU stream before closure, marks a package
closed only after a frame has been recorded, then hashes the complete package.
The UCP remains `incomplete` after `abort()`.

The writer does not infer a single camera/IMU timebase. Each image record
contains the clock-domain string selected by the Camera2 adapter, while sensor
samples preserve `SensorEvent.timestamp`. A caller must only label a camera
stream as sharing the elapsed-realtime timebase when Camera2 explicitly reports
that source for the selected camera.

## IMU recorder

`AndroidSensorRecorder` subscribes to default accelerometer and gyroscope
sensors at `SENSOR_DELAY_FASTEST`, preserves native values and per-sample
accuracy, and records the event timestamp in nanoseconds. It reports an average
delivered rate after stopping:

\[
f_{measured}=\frac{N-1}{(t_{last}-t_{first})/10^9}
\]

This is the average rate over the measurement interval; it does not describe
jitter, burst delivery or gaps. A future validation tool should compute
inter-sample interval distributions and missing-sample indicators as well.

## Integration still required

The activity that opens Camera2, receives still images, pairs `Image.timestamp`
with camera metadata and calls `appendFrame` is not implemented. Neither is
GNSS acquisition. The device profile and writer are intentionally separated so
those components can be tested independently before connecting them.

## Additional pure Kotlin core components

`CaptureSessionController` owns the expected order of operations: preflight,
sensor start, camera start, camera stop, sensor stop and UCP validation. Its
backend is injected, so JVM tests can simulate permission, storage and camera
failures without Android classes. `SENSOR_DEGRADED` is not silently treated as
ready: recording requires explicit `allowSensorDegraded = true`. This state
machine is not yet wired to `MainActivity`, Camera2 or `AndroidSensorRecorder`.

`KeyframeSelector` mirrors the default C++ policy for hard rejection gates and
weighted candidate scoring. It expects externally computed metrics; actual
feature matching, optical flow, blur/exposure estimation and parallax remain
unimplemented. Forced events such as junctions may override baseline/score
thresholds, but never override blur, exposure, overlap-safety or low-tracking
rejections.

The platform-independent Kotlin logic can be compiled and tested with the Kotlin
compiler (no Android SDK required):

```bash
./scripts/run_kotlin_core_tests.sh
```
