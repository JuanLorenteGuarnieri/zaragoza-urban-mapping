# 06 — Android capture workflow

## Session lifecycle

`idle → preparing → recording → stopping → validating → closed`

Failure/recovery states:
- `permission_denied`
- `camera_unavailable`
- `sensor_degraded`
- `storage_low`
- `interrupted`
- `incomplete`

The UI must distinguish a recording session from a successfully closed session.

## Before recording

1. Verify free storage and battery/thermal status.
2. Check camera, gyroscope, accelerometer and GNSS availability.
3. Load calibration matching the selected camera, resolution and focus mode.
4. Load a known UrbanMap package and confirm its CRS/map version.
5. Check clock synchronization metadata and sensor timestamps.
6. Run a short capture self-test and display missing/degraded sensors.

## During recording

- Keep sensor acquisition and image acquisition timestamped independently.
- Do not silently change camera lens, resolution, crop, stabilization or focus mode.
- If a camera reconfiguration is unavoidable, create a new stream/configuration segment and record it.
- Keep a lightweight tracking stream or a reproducible equivalent; do not retain only selected keyframes.
- Apply adaptive keyframe selection using several signals, not baseline alone.
- Record user events such as pause/resume, lens change, obstruction, walking interruption and forced keyframe.
- Show warnings for blur, low light, fast movement, sensor dropout and storage.

## Keyframe policy

A candidate keyframe score may combine baseline, parallax, overlap, image quality, tracking confidence and scene novelty. The score is a design scaffold, not a validated model. Thresholds must be calibrated using representative street segments and downstream reconstruction results.

Useful forced-capture events include corners, intersections, entrances, major changes in facade plane, occlusion boundaries and the end of a street segment. Avoid capturing only at uniform time intervals.

## Suggested initial experiment values

The following are starting hypotheses for controlled experiments, not defaults to trust blindly:
- tracking stream: 10–15 FPS if device throughput and thermal behaviour permit;
- IMU recording: preserve the device's native event stream and measured timestamps rather than forcing an assumed fixed rate;
- keyframe baseline: experiment around 0.3–1.5 m, adapting to distance and scene texture;
- adjacent keyframe overlap: investigate approximately 70–80% as an initial range;
- rotations: test 5–15° increments where useful.

The best thresholds depend on focal length, distance, scene texture, exposure, walking speed, rolling shutter and reconstruction pipeline. Run an ablation study rather than hard-coding these values as universal rules.

## After recording

Stop cleanly, flush all streams, finalize indexes and checksums, validate the package, and mark it closed. Offer export/transfer only after successful closure. If closure fails, preserve an `incomplete` package with a recovery report.
