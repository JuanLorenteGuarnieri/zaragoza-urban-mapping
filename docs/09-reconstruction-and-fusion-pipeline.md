# 09 — Workstation reconstruction and fusion pipeline

## Pipeline stages

```mermaid
flowchart TD
  I[Import UCP] --> V[Validate package and calibration]
  V --> T[Reprocess VIO / SLAM trajectory]
  T --> G[Georeference and optimize]
  G --> S[Sparse reconstruction / bundle adjustment]
  S --> D[Depth estimation and dense fusion]
  D --> C[Clean and classify point cloud]
  C --> M[Mesh and texture generation]
  M --> F[Compare and fuse with PNOA layers]
  F --> Q[Independent QA and review]
  Q --> P[Publish versioned tile]
  P --> E[Export map package / game assets]
```

## Stage 1 — Import and validation

Validate schema, file paths, checksums, timestamps, camera configuration and calibration references. Generate an import report. Never start expensive processing if required metadata is corrupt or ambiguous.

## Stage 2 — Trajectory estimation

Reprocess from original observations where possible. Save raw and optimized trajectories separately, including covariance/quality estimates and processing parameters. Track camera configuration changes and split streams appropriately.

## Stage 3 — Georeferencing

Transform into the project frame with explicit CRS/vertical transformations. Preserve the unconstrained local trajectory and the georeferenced trajectory as separate artifacts. Check for scale inconsistency, drift and suspicious deformations.

## Stage 4 — Sparse and dense reconstruction

COLMAP is a candidate for offline structure-from-motion/MVS experiments. It is not assumed to be the final pipeline. Test whether the image sequence and camera metadata are suitable, and use masks/segmentation only if they improve reliability. Dense depth estimation and fusion should be chunked to manage GPU memory.

## Stage 5 — Point-cloud processing

PDAL and Open3D/PCL are candidates for filtering, format conversion, registration and analysis. Preserve an unfiltered copy and log each filter. Avoid deleting outliers solely because they disagree with PNOA; they may represent real changes or valid facade details.

## Stage 6 — Surface and asset generation

Maintain separate deliverables:
- analysis point cloud;
- detailed reconstruction mesh;
- optimized game mesh with UVs/materials;
- LOD chain;
- collision mesh;
- optional simplified facade/building proxy.

A detailed photogrammetry mesh is rarely appropriate as a direct runtime asset. Decimation, topology cleanup, UV generation, texture baking, material consolidation and collision simplification are separate stages.

## Stage 7 — Fusion

Keep PNOA source, mobile reconstruction and fused output as separate layers. Fusion decisions should consider acquisition time, visibility, uncertainty, density, surface type and independent validation. Record rejected alternatives and unresolved conflicts.

## Stage 8 — Incremental publication

Publish to a staging release, validate file checksums and tile bounds, then atomically mark the release active. Preserve the prior accepted release for rollback.

## Workstation constraints

The target laptop has a mid-range mobile NVIDIA GPU with 8 GB VRAM. Treat GPU memory as a limited resource: process per image subset/tile, reduce depth-map resolution when needed, cap concurrent jobs and retain resumable intermediate outputs. The exact GPU model/driver/runtime must be recorded in each run.
