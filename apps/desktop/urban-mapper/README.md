# UrbanMapper workstation tools

There are two current entry points:

1. `python scripts/urban_mapper.py ...` — functional UCP lifecycle and
   validation commands. This is the supported way to create, append to,
   finalize, inspect and validate capture packages in v0.3.0.
2. `urban_mapper_cpp` — C++17 core diagnostic executable exposing tile-grid
   indexing, keyframe-policy evaluation and optional PROJ-backed coordinate
   transforms. It is not yet a full SLAM or reconstruction pipeline.

See `docs/16-ucp-tooling.md` for command examples and contract details.

Example geographic-to-projected transform (x/y is longitude/latitude for
EPSG:4326; the vertical label is declared identical and z is not converted):

```bash
./build/urban_mapper_cpp coord-transform EPSG:4326 EPSG:25830 unknown -0.8891 41.6488 250
```
