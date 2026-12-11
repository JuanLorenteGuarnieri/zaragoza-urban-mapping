# urban_core

Small dependency-free C++17 components shared by workstation and (eventually)
Android NDK targets. Current implemented pieces:

- `TileSchemeIndex`: deterministic projected-coordinate to tile mapping.
  Level 0 is the configured base tile size; each higher level halves it.
  Exact boundaries belong to the positive-side tile (`floor` convention).
- `KeyframePolicy`: configurable candidate score with separate hard rejection
  gates. Default values are experimental and must be tuned with measured data.

Not yet implemented: coordinate transforms (PROJ), pose graph/VIO integration,
point-cloud registration, geometric fusion, serialization and Android JNI.
