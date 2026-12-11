# 23 — Incremental UrbanMap updates

`scripts/map_delta.py` creates, validates and applies a checksummed delta between
two finalized UrbanMap releases of the same project.

## Create a delta

```bash
python scripts/map_delta.py create \
  data/releases/zaragoza_0_1 data/releases/zaragoza_0_2 \
  data/exports/zaragoza_0_1-to-0_2.delta
python scripts/map_delta.py validate data/exports/zaragoza_0_1-to-0_2.delta
```

The builder compares tile IDs and SHA-256 values and emits `add`, `replace` and
`delete` operations. The delta contains changed tile payloads and the target
release manifest. Both source releases must be valid/finalized and share the
same project ID, horizontal/vertical CRS metadata and tile scheme. A change to
those global properties requires a full release rather than this delta format.

## Apply to a new installation directory

```bash
python scripts/map_delta.py apply \
  data/releases/zaragoza_0_1 data/exports/zaragoza_0_1-to_0_2.delta \
  data/releases/installed_0_2
```

The base release is validated and its release ID must match the delta. The
installer copies the base into a staging directory, applies operations, writes
the target manifest and regenerates package checksums. The resulting release
must pass full validation before the staging directory is atomically renamed
to the destination. Existing base and destination directories are not modified.

## Intended mobile semantics

The same transaction model should be used by the future Android installer:
verify the delta and base release, stage changed files, validate the resulting
manifest/checksums, then atomically switch the active map pointer. Keep the
previous release until the new one has been opened successfully, and retain a
rollback path. This repository implements the workstation package semantics;
the Android download/install UI and filesystem recovery logic remain pending.

The delta is not a binary patch: each changed tile is copied as a complete
asset. This is intentionally simple and robust for early development. Tile
chunking and resumable transfer can be added later without changing the map
release's logical tile IDs.
