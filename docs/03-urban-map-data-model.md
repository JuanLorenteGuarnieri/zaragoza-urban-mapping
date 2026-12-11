# 03 — UrbanMap data model

## Entity hierarchy

```text
UrbanMapProject
  ├── ProjectReferenceFrame
  ├── SourceDataset* (PNOA tile, orthophoto, cadastral/OSM if licensed)
  ├── CaptureSession*
  ├── ProcessingRun*
  ├── UrbanTile*
  │     ├── TerrainLayer
  │     ├── BuildingContextLayer
  │     ├── StreetReconstructionLayer
  │     ├── FusedGeometryLayer
  │     └── PresentationAsset*
  └── MapRelease*
```

## IDs

Use stable UUIDs for project, session, processing run, geometry object and release. A tile has a deterministic ID derived from its grid scheme and level, not from its current filename. Never use a display name as a primary key.

## Tile hierarchy

Suggested starting hierarchy (to validate against practical workloads):
- PNOA source block: 1 km × 1 km (source distribution, not an UrbanMap requirement).
- UrbanMap management tile: 100 m × 100 m.
- Smaller presentation chunks: choose according to target device and game engine streaming needs.

A 100 m tile is a first experiment, not a fixed law. Store grid origin, tile size, level, CRS and boundary convention in the map manifest. Avoid ambiguous handling of points exactly on tile boundaries.

## Coverage state

Coverage is tracked per street-facing surface/segment, not merely per square map tile. Proposed states:
- `unknown`
- `not_observed`
- `captured_insufficient`
- `captured_candidate`
- `reconstructed`
- `validated`
- `needs_recapture`

Each state transition needs a timestamp and evidence reference. A coverage state is not a quality score by itself.

## Geometry records

Each published geometry object should carry:
- stable object ID and semantic category (if known),
- geometry URI and format,
- CRS/local frame,
- source session(s) and processing run(s),
- capture/observation time range,
- confidence/quality metrics,
- status (candidate, accepted, superseded, rejected),
- relation to prior versions,
- license/provenance information.

## Non-destructive source precedence

Do not assume PNOA is always newer or always more accurate than a phone capture. PNOA is an aerial observation from a specific acquisition epoch; mobile imagery is a street-level observation from another epoch. A fusion decision must use dates, surface visibility, uncertainty and independent QA. Retain both source layers when the conflict cannot be resolved.

## Database recommendation

Start with a local SQLite database. Add SpatiaLite only when spatial queries justify it. Keep large binary assets in files/object directories and reference them from the database. A database row should not be the only copy of critical metadata; releases must be exportable and backed up.
