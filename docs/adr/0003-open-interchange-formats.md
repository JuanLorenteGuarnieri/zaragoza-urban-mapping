# ADR-0003: Prefer open interchange formats initially

- **Status:** Proposed
- **Decision:** Prefer JSON for metadata, LAZ/LAS for point clouds, GeoPackage/GeoJSON for GIS exchange, PLY for research point clouds and glTF/GLB for mesh delivery. Custom binary formats are deferred until profiling demonstrates a need.

## Rationale

Open formats are easier to inspect, test, migrate and integrate with established tools. Mobile performance can be optimized later without prematurely fixing a custom binary contract.
