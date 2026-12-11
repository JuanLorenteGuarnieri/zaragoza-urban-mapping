# Local data directory

This repository intentionally contains no real PNOA tiles, street photos or
capture sessions. Downloaded source data and private street imagery should stay
outside source control.

Create these directories locally (they are ignored by Git):

```text
data/third_party/pnoa/       original LAZ/LAS and source products (read-only)
data/raw/                    imported UCP capture sessions
data/derived/               generated metadata, clouds, meshes and indexes
data/releases/               versioned UrbanMap packages
data/exports/                game-engine exports (GLB, textures, LODs)
```

Use `python scripts/pnoa_inventory.py` to index locally stored LAS/LAZ files.
Use `python scripts/inspect_pnoa_inventory.py --verify-hashes` to audit file
integrity and provenance completeness. See
[`docs/10-pnoa-and-external-data.md`](../docs/10-pnoa-and-external-data.md).

Keep original downloads immutable. Record source URL, acquisition/download
date, tile ID, survey epoch, checksum, CRS, vertical datum, license and
attribution. Do not commit private street captures or identifiable imagery to
a public repository without reviewing consent/privacy obligations.
