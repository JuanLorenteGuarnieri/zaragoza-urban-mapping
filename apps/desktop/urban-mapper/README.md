# UrbanMapper workstation tools

There are two current entry points:

1. `python scripts/urban_mapper.py ...` — functional UCP lifecycle and
   validation commands. This is the supported way to create, append to,
   finalize, inspect and validate capture packages in v0.3.0.
2. `urban_mapper_cpp` — C++17 core diagnostic executable exposing tile-grid
   indexing, keyframe-policy evaluation and optional PROJ-backed coordinate
   transforms. It is not yet a full SLAM or reconstruction pipeline.

See `docs/16-ucp-tooling.md` for command examples and contract details.

The C++ core can be built with the native generator or Ninja:

```bash
# Native generator (Visual Studio, Make, etc.)
cmake -S . -B build -DURBAN_BUILD_TESTS=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
ctest --test-dir build --output-on-failure

# Ninja generator (Windows, Ninja at C:\Android\ninja\ninja.exe)
cmake -S . -B build -G Ninja -DCMAKE_MAKE_PROGRAM=C:\Android\ninja\ninja.exe -DURBAN_BUILD_TESTS=ON
<path-to-ninja>\ninja.exe -C build
ctest --test-dir build --output-on-failure
```

Example geographic-to-projected transform (x/y is longitude/latitude for
EPSG:4326; the vertical label is declared identical and z is not converted):

```bash
./build/urban_mapper_cpp coord-transform EPSG:4326 EPSG:25830 unknown -0.8891 41.6488 250
```
