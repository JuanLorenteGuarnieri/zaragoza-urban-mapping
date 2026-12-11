# 26 — UCP session diagnostics (workstation)

## Purpose

`analyze-session` turns an imported UCP into a reproducible capture report. It
is intended to run immediately after importing a ZIP from UrbanCapture and
before starting photogrammetry or visual-inertial estimation.

It supports UCP 0.1.0 and 0.2.0. Structural validation, timestamp summaries and
JPEG header inspection use only the Python standard library. Optional pixel-level
image metrics use Pillow and NumPy (`requirements-image.txt`). The package is
validated before its files are trusted. A report can be written to
an external JSON file; the tool deliberately refuses to put the report inside
the UCP because doing so would invalidate the package's checksum inventory.

## Usage

```powershell
python scripts\urban_mapper.py import-session-zip `
  .\data\incoming\session.zip `
  .\data\raw\session_001

python scripts\urban_mapper.py analyze-session .\data\raw\session_001

python scripts\urban_mapper.py analyze-session .\data\raw\session_001 `
  --output .\data\processed\session_001_analysis.json

# Full machine-readable report on stdout.
python scripts\urban_mapper.py analyze-session .\data\raw\session_001 --json

# Optional pixel-level image metrics
python -m pip install -r requirements-image.txt

# Skip pixel decoding for very large sessions or faster structural diagnostics
python scripts\urban_mapper.py analyze-session .\data\raw\session_001 --skip-image-pixels
```

Exit code is `0` when the UCP validator reports no errors and `1` when package
validation fails. Without the optional image dependencies, pixel metrics are
reported as unavailable while all structural diagnostics still run. The
`--skip-image-pixels` option also bypasses thumbnail decoding for large sessions. A failed package receives a validation-only report: the
analyser does not continue reading untrusted paths or malformed streams.
Incomplete/recovered sessions may pass structural validation and can be
analysed, but the report keeps `session.status=incomplete` and recommends not
using them as production inputs until reviewed.

## Measurements

### Frames

- Count and frame-kind distribution.
- Indexed pixel dimensions and total/mean image bytes.
- Camera sensor timestamp interval statistics (minimum, median, p95, maximum,
  overall rate) without converting the timestamps to another clock.
- ImageReader callback-arrival elapsed-realtime interval statistics in a
  separate series.
- Count of `TotalCaptureResult` records that were not paired with an image.
- JPEG Start Of Image / Start Of Frame header check and encoded dimensions.
- Optional Pillow pixel analysis on a thumbnail: Laplacian-variance sharpness
  proxy, luminance percentiles, dark/bright pixel fractions, exact SHA-256
  duplicates and adjacent difference-hash near-duplicate candidates.
  Low-sharpness ranking is relative to that session; exposure bands and
  perceptual-hash candidates are heuristic and require visual review.
  Nothing is deleted or automatically rejected.
- Pixel analysis does not measure optical blur in a calibrated way, MTF, colour
  fidelity, motion direction, baseline, parallax or image overlap.

### IMU

Samples are grouped by `(sensor_type, sensor_id)` so calibrated and uncalibrated
channels are not merged. For each group the report includes sample count,
time span, mean event rate and interval statistics. Intervals greater than
three times that stream's median are counted as *long intervals*, not declared
sensor drops. Scheduler pauses and intentional app lifecycle events can also
produce long intervals.

A rate below 50 Hz is a review heuristic only, not a universal sensor/VIO
acceptance specification. Confirm the full interval distribution against the
intended estimator and walking conditions.

### GNSS

The report includes fix count, event rate, elapsed-realtime span, reported
horizontal/vertical accuracy percentiles, mock-fix count, altitude-reference
counts and WGS84 geographic bounds. It never upgrades phone GNSS to survey
control. Android altitude remains ellipsoidal and must be transformed before
comparison with orthometric PNOA heights.

## Clock-domain rules

This distinction is critical for the Vivo V2109 profile supplied to the
project:

- `camera_timestamp_source=unknown` means `SENSOR_TIMESTAMP` is kept in its
  camera-specific clock domain. `image_callback_elapsed_realtime_ns` is only
  callback-arrival time and must not be used as exposure time.
- The analyser reports camera/IMU fusion as **blocked** for that case. It does
  not fit an offset or drift from callback times.
- If Camera2 declares `REALTIME`, the camera timestamp uses Android's
  `elapsedRealtime` time base and can be compared by clock contract with
  `SensorEvent.timestamp` / `Location.elapsedRealtimeNanos`. This establishes
  clock-domain comparability only. It does not prove a measured synchronization
  residual, camera-IMU extrinsics or calibration quality.
- GNSS and IMU have elapsed-realtime timestamps in UCP 0.2.0; their observation
  spans can therefore be compared even when camera time remains unknown.

## Processing gates and limitations

The report uses explicit states for package integrity, image sequence, accel,
gyro, clock comparability, intrinsics, camera-IMU extrinsics and GNSS presence.
It also marks image overlap and metric georeferencing as unmeasured. Manual
still capture does not encode camera positions, so no frame baseline,
parallax, overlap or trajectory can be inferred from this report.

Passing UCP validation is necessary but not sufficient for COLMAP, VIO or
metric 3D reconstruction. Review the report and confirm calibration and field
experiments separately before enabling those stages.
