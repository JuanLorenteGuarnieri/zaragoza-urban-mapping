# 12 — Vivo Y33s device validation checklist

The target phone is treated as an **unverified RGB-camera + Android sensors device** until capability tests are run. Do not assume that a marketed megapixel count is available through the selected Camera2 stream, that RAW capture is supported, or that sensor rates are stable at the required load.

## Camera capability test

Record:
- Android build, camera IDs and lens facing;
- Camera2 hardware level and available capabilities;
- supported output sizes/formats and achievable FPS ranges;
- focal length, sensor size/active array and crop region where exposed;
- distortion/calibration metadata availability;
- exposure time, ISO, focus controls and stabilization modes;
- RAW capability and RAW image dimensions if present;
- rolling-shutter characteristics (must be measured if not exposed);
- timestamp source and timestamp monotonicity;
- thermal/performance behaviour during a long capture.

## IMU test

For accelerometer and gyroscope, record:
- sensor name/vendor/version;
- resolution, maximum range and reported minimum delay;
- actual event rate under load;
- timestamp domain and monotonicity;
- missing samples, batching and jitter;
- orientation/axis convention.

Do not assume 100–200 Hz is available simply because that is desirable. Preserve the actual sensor event timestamps and measure the delivered rate.

## GNSS test

Measure outdoor fix availability, reported horizontal/vertical accuracy, update rate, dropout and repeatability at known points. Preserve the original provider values and status. GNSS is an aiding observation, not guaranteed ground truth.

## Calibration experiments

- Intrinsics per physical lens and relevant resolution/crop configuration.
- Camera-to-IMU extrinsics and temporal offset.
- IMU bias/noise characterization.
- Rolling shutter readout timing if relevant.
- Focus configuration stability (prefer a controlled fixed-focus strategy if the API/device permits).

## Deliverable

A signed-off `device_profile.json` containing raw capability reports, chosen stream configuration, calibration IDs, known limitations and test date. Re-run the profile after OS, app or camera configuration changes.
