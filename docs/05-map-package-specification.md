# 05 — UrbanMap package and incremental update specification

## Purpose

The phone needs a compact, read-only spatial context for capture feedback. It does not need the complete LAZ collection, dense meshes or original photographs.

## Package contents

```text
urbanmap_<project>_<version>/
  map_manifest.json
  crs.json
  tiles/index.json
  tiles/<tile-id>/
    terrain.lod0.bin          # optional simplified terrain representation
    buildings.lod0.bin        # simplified building context/footprints
    reference_cloud.lodX.bin # optional decimated point cloud
    coverage.json
  checksums.sha256
```

Exact binary encodings are **not decided** in v0.1. Start with documented, inspectable formats (GeoJSON/GeoPackage for GIS, LAZ/PLY for research, GLB for mesh interchange) and only introduce compact custom binaries after profiling demonstrates a need.

## Manifest

Include project ID, map release ID, semantic version, creation timestamp, horizontal/vertical CRS, local-frame origin, tile scheme, source dataset provenance, supported layer types, minimum reader version and checksums.

## Incremental update

An update package must declare:
- base map release ID and version;
- target release ID and version;
- additions, replacements and deletions (deletions should be rare and explicit);
- tile-level checksums;
- transform changes affecting dependent tiles;
- migration/compatibility requirement.

Apply updates transactionally: stage files, verify checksums and base version, then switch the active release pointer. Preserve the previous release for rollback. Never partially apply a package.

## Mobile payload budget

Set payload limits from real device storage and rendering measurements. Start by transferring only nearby management tiles plus a configurable safety margin. Use LODs and decimated geometry. Do not ship raw capture frames to the phone as part of the map package.
