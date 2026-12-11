# 04 — Urban Capture Package (UCP) specification

**Current Android format:** `ucp_version = 0.2.0`. The workstation tooling
continues to read legacy UCP 0.1.0. Both formats are development contracts;
breaking changes are allowed before 1.0. The UCP is independent of the SLAM
or photogrammetry implementation.

## Purpose

A UCP is a self-contained, portable record of one capture session. It preserves original observations and enough metadata to reproduce downstream processing. The directory can be copied as-is or archived as a ZIP; the archive extension is not part of the schema.

## Directory layout

```text
session_<UTC-date>_<short-id>/
  manifest.json
  calibration/
    device_info.json
    camera_intrinsics.json
    camera_imu_extrinsics.json
    imu_calibration.json
  frames/
    tracking/                 # optional original tracking frames/video
    keyframes/                # selected high-quality still images
  sensors/
    imu.csv                   # interim readable format; binary format later
    gnss.csv
    camera_timestamps.csv
    sensor_status.json
  tracking/
    camera_poses.csv          # provisional only; never treated as ground truth
    pose_covariances.csv
  metadata/
    frame_index.json
    keyframe_index.json
    capture_events.json
    quality_metrics.json
  references/
    pnoa_tiles.json
    map_version.json
  checksums.sha256
```

The manifest is mandatory. Some streams may be absent, but their absence and reason must be explicit in `sensor_status.json` and the manifest. Empty or missing streams must never be silently interpreted as zero-valued measurements.

## Manifest requirements

- schema and UCP version;
- session UUID, creation and closure state;
- device/app/software build information;
- capture profile and camera configuration;
- clock domains and time mapping metadata;
- coordinate reference metadata for GNSS/poses;
- relative paths for all data streams;
- calibration IDs/versions;
- reference map package ID/version;
- capture start/end monotonic timestamps;
- count summaries;
- integrity/checksum status.


## UCP 0.2.0 clock and stream semantics

The Android 0.2.0 writer distinguishes three time domains rather than assuming
all timestamps share one monotonic clock:

- `android_sensor_event_elapsed_realtime_ns`: native `SensorEvent.timestamp`
  for accelerometer and gyroscope samples.
- `android_elapsed_realtime_ns`: Android `Location.elapsedRealtimeNanos`
  for GNSS fixes and the session's primary monotonic clock.
- `camera2_unknown:<cameraId>` when the Camera2 timestamp source is UNKNOWN;
  this timestamp is retained as `camera_timestamp_ns`, but is not directly
  comparable with IMU/GNSS time. For Camera2 REALTIME, the frame clock domain
  is `android_elapsed_realtime_ns` and comparability is explicitly true.

The frame index stores `image_callback_elapsed_realtime_ns` separately. It is
only the callback-arrival time; it must never be treated as exposure time or
used as an implicit camera/IMU offset. Camera timestamp monotonicity is checked
within the camera stream, not across unrelated clocks.

`imu.csv` stores native axes/units, accuracy and optional uncalibrated bias
columns. `gnss.csv` stores elapsed-realtime timestamp, UTC timestamp, provider,
latitude/longitude, optional altitude and accuracy/motion metadata, mock flag
and `altitude_reference`. An Android location altitude is labelled
`WGS84_ELLIPSOID`; no orthometric conversion is performed by UrbanCapture.

Startup recovery changes a manifest left in `recording` to `incomplete`,
recounts committed records, truncates only an incomplete final CSV row and
rebuilds checksums. Recovery never invents missing records, a closure time or
`status=closed`.

## Frame requirements

Each frame record should include:
- unique frame ID and relative file path;
- original camera timestamp and clock domain;
- image dimensions, pixel format and orientation;
- camera ID/lens ID and calibration reference;
- exposure time, ISO, focus distance and focal metadata when available;
- whether it is a tracking frame, keyframe or both;
- image checksum;
- capture-time quality fields (sharpness proxy, clipping/exposure flags, motion estimate) where measured.

A missing camera field is different from a measured value of zero. Use null/omission plus an availability flag.

## IMU requirements

Preserve original raw sensor values, sensor type, axes, units, sampling timestamps, accuracy/status and device identifier. Do not silently convert axes or units in the raw stream. Derived, calibrated values belong in separate outputs with calibration provenance.

## GNSS requirements

Preserve latitude/longitude/altitude as received, fix timestamp, horizontal/vertical accuracy if available, provider, fix quality/status, speed/bearing if present and altitude reference if known. Store projected coordinates only as derived values with transformation provenance.

## Crash safety and closure

- Write data to a temporary/in-progress session directory.
- Append records in a recoverable way; periodically flush metadata and data.
- On normal stop, flush all streams, finalize indexes and checksums, validate required files, then change state to `closed`.
- After a crash, the session remains `incomplete`; a recovery tool may rebuild indexes but must not fabricate missing samples.
- The importer must reject path traversal, absolute paths and unexpected external references.

## Integrity

`checksums.sha256` uses one relative file path per record. The manifest includes the checksum file path and algorithm. The importer validates all listed files and reports unlisted files. File order is not semantically significant.

## Compatibility policy

- Patch: clarifications that do not alter parsing.
- Minor: new optional fields or new optional streams.
- Major: changed meaning, required fields or binary layout.

Every schema change must include an example, migration note and compatibility test. This initial project does not promise compatibility between 0.x versions.
