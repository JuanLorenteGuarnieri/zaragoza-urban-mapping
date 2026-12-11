# 12 — Vivo V2109 device validation

The first device profile has now been exported from the user's Vivo V2109
(V2109 / 2109_EEA), running Android 13 / API 33. This updates the earlier
unknown-device assumption, but the JSON is still a capability report rather
than proof of sustained performance or calibration quality.

## Supplied profile observations

- Rear camera: ID `0`, facing back, Camera2 hardware level `FULL`, sensor
  orientation 90°, active array 4080 × 3060, focal length approximately
  3.96 mm and advertised f/1.8 aperture.
- Regular JPEG and YUV outputs reach 4080 × 2296. The separately advertised
  high-resolution JPEG list includes 4080 × 3060 and 4032 × 3024; RAW_SENSOR
  also advertises 4080 × 3060. UrbanCapture now includes high-resolution JPEG
  sizes in its still-capture candidates, but RAW_SENSOR is not captured yet.
- Rear camera `sensor_timestamp_source` is `unknown`. Consequently, do not
  compare its `SENSOR_TIMESTAMP` directly with IMU/GNSS elapsed-realtime
  timestamps. The frame callback-arrival timestamp is not an exposure-clock
  substitute.
- The physical accelerometer and gyroscope report a 5000 µs minimum delay
  (200 Hz derived from the advertised minimum, not a measured event rate).
  Calibrated and uncalibrated variants are advertised.
- A rotation-vector sensor is also advertised, but the current raw recorder does
  not use it as an orientation ground truth.
- Camera FPS ranges include 5–30 fps combinations, but actual still-capture
  latency, preview/JPEG stream coexistence, sensor-rate delivery and throttling
  have not been measured here.

### v0.8.0 IMU sampling correction

The failure above was caused by the previous source using
`SensorManager.SENSOR_DELAY_FASTEST`, which requests a sampling period of 0 µs.
Version 0.8.0 declares `android.permission.HIGH_SAMPLING_RATE_SENSORS` in the
manifest and uses an explicit period no faster than 5,000 µs. This avoids an
unbounded fast-rate request. The permission is normal/install-time and should
not be granted through a dangerous runtime permission dialog.

The Vivo profile advertises `min_delay_us=5000` for accelerometer and gyro, so
the app requests 200 Hz nominally. The actual delivered rate is measured in the
session. If the exact old error persists, confirm the installed APK is v0.8.0,
rebuild/reinstall, inspect the merged manifest and search for any remaining
`SENSOR_DELAY_FASTEST` registrations.

## Camera capability test

Record: actual JPEG size selected by the app (including whether a high-resolution
still mode was selected); whether fallback occurred; time
from capture request to image callback and file commit; Camera2 timestamp
monotonicity; capture-result pairing success; exposure/ISO/focus metadata;
image decode success; and thermal/storage behaviour over a representative walk.
Test the advertised RAW path separately before deciding whether to replace JPEG
as the principal photogrammetry input.

For every capture, retain both `CaptureResult.SENSOR_TIMESTAMP` and the
`ImageReader` timestamp. The timestamp identifies the start of exposure of the
first row; callbacks are asynchronous. With `UNKNOWN`, only within-camera
monotonic ordering is assumed.

## IMU test

The profile advertises calibrated and uncalibrated accelerometer/gyroscope
streams. The app currently subscribes to available variants and preserves
separate sensor IDs. Inspect each variant independently: event counts, sample
interval histograms, duplicate/near-duplicate streams, timestamp monotonicity,
missing intervals, event accuracy and bias stability. Do not equate the 5000 µs
minimum advertised delay with a sustained 200 Hz measurement.

## GNSS test

Capture outdoors and in an urban canyon. Inspect time-to-first-fix, horizontal
and vertical accuracy, update interval, dropouts, mock flag and repeatability
at known points. Keep `Location.elapsedRealtimeNanos` and UTC `Location.time`
separate. Android location altitude is ellipsoidal; do not fuse it with PNOA
orthometric heights without a validated vertical transformation.

## Calibration experiments

- Camera intrinsics and distortion for the selected camera, focus and JPEG
  resolution/crop configuration.
- Temporal camera/IMU offset and drift. Because Camera2 reports UNKNOWN, this
  needs a dedicated synchronization experiment and uncertainty estimate; do
  not estimate it from callback-arrival timestamps alone.
- Camera-to-IMU extrinsics and IMU bias/noise.
- Rolling-shutter readout timing.

## Acceptance deliverable

A versioned device-validation record containing the original profile, selected
stream configuration, real measured event-rate/latency distributions, sample
loss, GNSS diagnostics, calibration IDs, known limitations and test date.
Repeat after OS, app, or camera configuration changes.
