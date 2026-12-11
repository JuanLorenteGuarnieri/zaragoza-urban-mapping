# 01 — System architecture

## Context and high-level flow

```mermaid
flowchart LR
    P[PNOA / reference GIS data] --> W[UrbanMapper: workstation]
    W -->|lightweight map package| M[UrbanCapture: Android]
    M -->|offline walk| U[UCP session]
    U -->|manual transfer| W
    W --> A[Trajectory + georeferencing]
    A --> R[Photogrammetry + reconstruction]
    R --> F[Non-destructive fusion + QA]
    F --> V[Versioned UrbanMap]
    V --> G[GLB / game assets]
    V -->|incremental export| M
```

## Components

### UrbanCapture (Android)
Responsibilities:
- Query device camera and sensor capabilities at runtime.
- Capture frames using a stable camera configuration where possible.
- Record IMU and GNSS observations with timestamps and status.
- Run a provisional local visual/inertial tracker (future implementation).
- Select high-value keyframes while preserving enough tracking observations for later reprocessing.
- Display the preloaded map, capture path, coverage and quality indicators.
- Write a crash-tolerant UCP session and verify closure/checksums.

It must not be responsible for final city-wide optimization or dense reconstruction.

### UrbanMapper (workstation)
Responsibilities:
- Import and validate UCP sessions.
- Maintain PNOA source data and other geospatial references.
- Recompute trajectories and optimize multi-session constraints.
- Register observations to the project CRS and vertical datum.
- Run sparse/dense reconstruction, fusion and quality checks.
- Maintain immutable source layers plus derived, versioned products.
- Export map packages and game-ready assets.

### urban_core (shared C++)
Contains stable domain types, coordinate/time abstractions, package contracts and algorithm-independent utilities. It must not depend on Android APIs, a GUI framework or a particular SLAM library.

## Offline boundary

There is no required network path between the phone and workstation. The phone receives a map package before a walk and exports UCP afterwards. Physical transfer is the default. Local Wi-Fi is an optional convenience, not a protocol dependency.

## Data layers

1. **Reference layer:** original PNOA/GIS data, read-only and source-attributed.
2. **Observation layer:** original images, sensor streams, provisional poses and capture metadata.
3. **Reconstruction layer:** estimated camera trajectory, sparse/dense points, depth maps and meshes.
4. **Fused city layer:** reconciled geometry with provenance and confidence.
5. **Presentation layer:** simplified tiles, LODs, textures, collision meshes and GLB exports.

Never collapse these layers into a single untraceable mesh.

## Important coordinate distinction

The project working horizontal CRS for mainland Zaragoza is expected to be ETRS89 / UTM zone 30N (EPSG:25830), subject to verification of each source. PNOA elevation products commonly use orthometric heights. GNSS may report ellipsoidal height. A vertical transformation/geoid model is required before comparing heights; horizontal CRS conversion alone does not solve this.

## Reliability model

Capture sessions should be append-only while recording. A session is marked `closed` only after all streams are flushed, the frame index is finalized and integrity checks are recorded. Workstation processing writes to a new run directory and publishes only after validation. A failed run must not corrupt the last accepted map version.
