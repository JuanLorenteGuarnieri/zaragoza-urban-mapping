# 00 — Project charter

## Vision

Create a progressively improving, geographically coherent 3D representation of Zaragoza from pedestrian capture sessions. The long-term deliverable is not merely a photogrammetry model: it is a maintained city dataset that can be queried, streamed and exported into interactive applications and games.

## Scope

### In scope
- Android offline capture of camera frames, IMU and GNSS observations.
- Camera/IMU calibration and timestamp integrity.
- Adaptive keyframe selection and local tracking metadata.
- Portable UCP session format.
- Workstation-side validation, visual-inertial trajectory estimation, georeferencing and bundle adjustment.
- Dense street-level reconstruction and geometric fusion with authoritative/contextual data.
- Tile-based map versioning, lightweight phone map packages and game asset exports.

### Out of scope for the first milestone
- Live streaming from phone to workstation.
- Cloud processing, user accounts or multi-user collaboration.
- Automatic semantic understanding of every urban object.
- Survey-grade absolute positioning from an unmodified consumer phone.
- A complete, fully detailed city model in one capture campaign.
- Runtime integration with a particular game engine. GLB/glTF is the initial interchange target.

## Target operating model

1. Prepare a local reference map on the workstation.
2. Export a small map package to the phone before a walk.
3. Capture offline, with local tracking and quality feedback.
4. Copy the closed session to the workstation (USB, local Wi-Fi or removable storage).
5. Validate and process the session on the workstation.
6. Review alignment and reconstruction quality.
7. Publish a new map version and optionally export an updated phone package.

## Primary quality principles

- Every generated object must preserve source provenance and capture date.
- Unknown or conflicting geometry must remain explicitly uncertain; do not silently overwrite it.
- All coordinate transforms must declare source and destination CRS and vertical datum.
- Sensor timestamps must retain their original clock domain.
- A processing run must be repeatable from recorded inputs and parameters.
- A visually plausible result is not sufficient; geometry must pass measurable validation.

## Initial success criterion

A single short street segment or one urban block is captured and reconstructed end-to-end. The session is self-contained, raw observations remain available, the estimated trajectory is registered to the reference frame with independently checked error, the street-facing geometry is reconstructed without obvious scale drift/duplication, and an incremental map package can be opened by the phone-side viewer.
