# 19 — LAS/LAZ header inspection

The workstation now has a dependency-free reader for the fixed LAS public
header and its standard Variable Length Records (VLRs). It also works on the
public header at the start of a LAZ file, because LAZ compression affects point
data rather than replacing the LAS header structure.

## Run the inspector

```bash
# Human-readable JSON summary to stdout.
python scripts/inspect_las_header.py data/third_party/pnoa/example.laz

# Persist the same report as a sidecar; include up to 2 KiB preview for WKT VLRs.
python scripts/inspect_las_header.py data/third_party/pnoa/example.laz \
  --include-vlr-text --json data/derived/pnoa_metadata/example_header.json

# Equivalent command through the main CLI.
python scripts/urban_mapper.py inspect-las data/third_party/pnoa/example.laz
```

The report includes LAS version, file identifiers, header and point-data
offsets, point format, compression flag, point record length, legacy/extended
point count, coordinate scale and offset, bounds, and VLR directory entries.
Recognized CRS-related VLRs are identified by their record identifiers. WKT is
only previewed when requested.

## Interpretation limits

This first inspector intentionally does **not**:

- decode LAS/LAZ point records or validate LAZ chunk tables;
- parse Extended VLRs (EVLRs), waveform packets or extra-byte dimensions;
- fully interpret GeoTIFF GeoKeys or derive an EPSG code from WKT;
- identify a vertical datum from numeric Z bounds;
- verify the PNOA acquisition epoch, classification correctness or license;
- transform coordinates or rewrite the source file.

The report therefore sets `crs_interpretation` to `not_performed` and
`vertical_datum` to `unknown`. A missing CRS VLR does not prove that the file
has no CRS; metadata may exist in an EVLR or in the authoritative delivery
metadata. Likewise, a WKT text preview is evidence to inspect, not a fully
validated CRS decision.

Use the authoritative CNIG product metadata and, where available, PDAL/GDAL or
another independent parser to cross-check the header. Preserve original LAZ
files unchanged. Any reprojection, classification extraction or decimation
must be written to a separate derived-data location.
