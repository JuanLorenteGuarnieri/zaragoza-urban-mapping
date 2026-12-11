# 02 — Coordinate systems, geometry and time

## Coordinate reference system policy

Every geospatial object must record:
- horizontal CRS authority/code (e.g. EPSG code),
- axis order and units,
- vertical datum and units,
- coordinate epoch if relevant,
- transformation pipeline and grid files used,
- source CRS and destination CRS for every derived transform.

For mainland Zaragoza, EPSG:25830 is the proposed project horizontal CRS. This is a project default, not permission to assume every external file uses it. Inspect metadata and verify the source.

The C++ `CoordinateTransformer` uses PROJ when CMake finds it. CRS-to-CRS
operations are normalized to traditional GIS axis order: longitude/latitude
for geographic input and easting/northing for projected output. If PROJ is not
available at build time, construction fails explicitly rather than returning
unchanged coordinates. PROJ network access is disabled; transformation grids
must be installed locally and can be supplied as semicolon-separated search
directories in `TransformDescription.grid_resources`.

## Vertical reference

Do not compare ellipsoidal GNSS heights directly with orthometric PNOA heights. Store the original GNSS altitude and its declared vertical reference, then store a separately derived orthometric height only after applying a documented vertical transformation. Record the geoid model and version.

The current C++ transformer requires explicit vertical-datum labels. If the
labels differ, an explicit PROJ pipeline is required. Matching labels only
mean the vertical coordinate is passed through unchanged; this does not verify
that the label is factually correct. An explicit pipeline must really implement
a 3D vertical conversion—providing a horizontal-only pipeline does not make a
vertical conversion safe.

## Local mapping frame

Large UTM coordinates are inconvenient for graphics and numerical optimization. Use a local Cartesian frame (ENU or project-local) around a documented origin for SLAM/graphics operations:
- persist the origin in project coordinates,
- define axis orientation and handedness,
- record transform direction explicitly (e.g. `T_utm_from_local`),
- avoid repeatedly changing the origin after assets are published.

## Pose convention

A pose must identify both frames and transform direction. Preferred notation:

`T_A_from_B`: transforms coordinates expressed in frame B into frame A.

For camera poses, record the camera frame convention (axis directions) and whether the stored pose is camera-to-world or world-to-camera. Do not rely on ambiguous fields named only `pose` or `extrinsics`.

## Quaternion convention

Where quaternions are used, record component order (`xyzw` or `wxyz`), handedness and multiplication convention. Normalize only after validating that the input is finite and non-degenerate.

## Time model

Keep at least these values separate:
- **sensor monotonic timestamp:** original device-clock timestamp used for ordering/synchronization;
- **UTC wall-clock timestamp:** human-readable absolute-time estimate;
- **clock mapping:** offset/drift model linking monotonic time to UTC;
- **uncertainty:** synchronization uncertainty in nanoseconds;
- **clock domain:** source clock identifier.

Do not sort sensor streams using wall-clock timestamps when monotonic sensor timestamps are available. Wall clocks can jump or be adjusted.

For Camera2, inspect `SENSOR_TIMESTAMP` and the device's timestamp source. On supported configurations, `REALTIME` can share the time base with Android elapsed realtime; this must be verified on the target phone and recorded. IMU and GNSS timestamps need their own documented source and conversion.

## Precision and uncertainty

All estimates should carry uncertainty where possible. Do not encode a point as centimetre-accurate merely because it is stored in metres. A consumer phone GNSS fix, VIO trajectory and PNOA point have different error models. Registration must account for them separately.
