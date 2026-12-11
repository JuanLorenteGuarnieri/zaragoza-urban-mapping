# Test strategy

Tests are grouped by contract and processing stage. The currently implemented
suites validate the workstation-side package mechanics and foundational C++
algorithms; they do not prove camera calibration, metric reconstruction or
visual quality.

Implemented test groups:
- C++ tile-index boundary/negative-coordinate semantics and keyframe-policy gates.
- UCP session creation, append, finalization, checksums, timestamps, path safety and orphan detection.
- PNOA inventory scanning, provenance preservation, audit/hash mismatch and duplicate detection.
- UrbanMap release creation, tile packaging, immutable finalization, schema validation and tamper detection.
- Pure Kotlin keyframe scoring and capture-session lifecycle state transitions.

Planned suites:
- timestamp clock offset/drift and out-of-order cross-sensor events;
- calibration reprojection, IMU-camera extrinsics and temporal offset;
- geospatial CRS transforms and vertical datum handling;
- trajectory scale, drift, loop closure and independent checkpoints;
- reconstruction repeatability, image registration, depth consistency and facade coverage;
- fusion source provenance, conflict preservation and alignment robustness;
- export GLB validity, bounds, LODs, collisions and incremental rollback.
