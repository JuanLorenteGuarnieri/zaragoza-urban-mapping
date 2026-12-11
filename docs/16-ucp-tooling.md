# 16 — UCP workstation tooling (implemented in v0.3.0)

The repository now includes a Python standard-library UCP utility. It is the
first runnable vertical slice of UrbanMapper; it does not attempt SLAM,
photogrammetry or sensor fusion.

## Commands

Create a session:

```bash
python scripts/urban_mapper.py create-session data/raw/walk_001 \
  --manufacturer vivo --model "Vivo Y33s" --android-api 33
```

Append a JPEG/PNG/WebP/TIFF payload. Dimensions and the timestamp domain must
come from the capture metadata; do not estimate them from the filename:

```bash
python scripts/urban_mapper.py append-frame data/raw/walk_001 ./frame_0001.jpg \
  --timestamp-ns 123456789000 --clock-domain python_time.monotonic_ns \
  --width 4000 --height 3000 --kind keyframe --camera-id 0
```

The CLI copies the source image into `frames/keyframes/`, hashes the copied
bytes, updates `metadata/frame_index.json` and updates the manifest. Frame
timestamps must be strictly increasing within this stream. `append-frame`
currently accepts image metadata from the caller; it does not decode the image
or prove that the declared dimensions match the file header.

Validate or inspect at any point:

```bash
python scripts/urban_mapper.py validate-session data/raw/walk_001
python scripts/urban_mapper.py inspect-session data/raw/walk_001
```

Close the session after all files have been flushed:

```bash
python scripts/urban_mapper.py finalize-session data/raw/walk_001
```

The first indexed frame establishes the session monotonic clock domain and
start timestamp. For a device-clock session, the workstation must not invent
an end timestamp from its own monotonic clock. Supply
`--end-timestamp-ns` from the exact same device clock, or let the Android
writer finalize the session on the phone.

An empty capture cannot be finalized. A finalized package becomes immutable to
the CLI; append attempts fail rather than rewriting a closed session.

## Integrity convention

`checksums.sha256` contains SHA-256 hashes for every regular file in the UCP
except `checksums.sha256` itself. This avoids a recursive checksum. The
manifest is included. `integrity.verified=true` means the checksum inventory
was generated and is expected to cover all package files. The validator checks
listed hashes, missing files, unlisted files and paths resolving outside the
package. Symlinks and path traversal are rejected.

Frame-level hashes in `metadata/frame_index.json` provide an additional
cross-check. The checksum inventory and frame hash are intentionally
redundant: they protect both file-level integrity and the semantics of the
frame record.

## Current limitations

- The command-line append operation is for importing externally captured image
  files, not a live camera interface.
- IMU and GNSS CSV/binary stream writers are not implemented yet.
- The CLI accepts manually supplied dimensions and clock-domain strings; the
  future Android writer must populate these from Camera2/SensorManager metadata.
- JSON Schema validation is performed for repository examples in CI; the UCP
  runtime validator additionally enforces package-specific filesystem and
  temporal invariants.
- The UCP is version `0.1.0`; its contract is still allowed to change before
  the first `1.0.0` release.
