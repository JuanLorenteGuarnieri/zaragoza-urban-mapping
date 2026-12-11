# 21 — COLMAP image reconstruction workflow

`scripts/run_colmap.py` orchestrates a reproducible COLMAP CLI pipeline from a
folder of images. It is independent of Android capture: a folder of suitable
images from any camera can be used to exercise the workstation pipeline.

## Requirements and input

- Install COLMAP separately and make `colmap` available on PATH. COLMAP is not
  bundled with this project; download a release build from
  https://github.com/colmap/colmap/releases. On Windows, choose
  `colmap-x64-windows-cuda.zip` (GPU/CUDA) or `colmap-x64-windows-nocuda.zip`
  (CPU-only) and add the extracted `bin/` directory to `PATH`. The CUDA build is
  self-contained and does not require a separate CUDA Toolkit installation; the
  no-CUDA build must not be used with GPU options.
- Put original images in a dedicated directory; do not resize or recompress the
  only copy. Keep capture order in filenames if using sequential matching.
- Prefer fixed focus/exposure and substantial overlap. Avoid motion blur,
  moving traffic/pedestrians and large viewpoint jumps.
- Supply camera calibration when known through a future calibration integration;
  the current wrapper only selects a COLMAP camera model and single-camera mode.

## Known issues with COLMAP 4.2.1

- COLMAP 4.2.1 renamed Sift GPU options. The wrapper now emits
  `--FeatureExtraction.use_gpu` and `--FeatureMatching.use_gpu`; older
  `--SiftExtraction.use_gpu` / `--SiftMatching.use_gpu` are rejected with
  `unrecognised option`.
- The COLMAP mapper requires the `--output_path` directory (`sparse/`) to exist
  before it runs. The wrapper creates it automatically, but if you invoke
  `colmap mapper` manually you must create the directory first.
- On Windows, COLMAP 4.2.1 can crash with exit code 3221226505 (0xC0000409)
  while shutting down *after* writing its output file successfully. This is
  most visible with `stereo_fusion`, which may leave an empty directory named
  `fused.ply` instead of the output file. Delete the empty directory and
  re-run `stereo_fusion`; if `fused.ply` exists as a non-empty file, the step
  succeeded despite the non-zero exit code.
- The Windows CUDA build cannot write a text model via
  `model_converter --output_type TXT` (it crashes on shutdown); use
  `--output_type PLY` instead.

## Sparse reconstruction

```bash
python scripts/run_colmap.py data/imported/session/images data/derived/colmap/run01 \
  --camera-model OPENCV --matching sequential --dry-run \
  --save-plan data/derived/colmap/run01/commands.json

python scripts/run_colmap.py data/imported/session/images data/derived/colmap/run01 \
  --camera-model OPENCV --matching sequential
```

For unordered images, use `--matching exhaustive` if the set is small enough.
For multiple physical cameras or varying intrinsics, use `--per-image-camera`
only when the input truly contains distinct camera models; otherwise it can
weaken self-calibration. Camera model choice must be consistent with the actual
lens and calibration.

## Dense reconstruction and meshing

```bash
python scripts/run_colmap.py data/imported/session/images data/derived/colmap/run01 \
  --camera-model OPENCV --matching sequential --dense
```

The dense pipeline performs image undistortion, PatchMatch stereo, stereo
fusion and Poisson meshing. It can require substantial GPU memory, system RAM
and disk space. Run on a short image subset first. The output is a research
reconstruction, not yet a clean game asset; inspect scale, holes, floating
components, facade completeness and texture quality.

### Dense pipeline step-by-step (UCP bridge)

When using `colmap-from-session --dense`, the wrapper executes these COLMAP
steps in order:

1. `feature_extractor` — extracts SIFT features from every image (GPU if
   enabled).
2. `sequential_matcher` / `exhaustive_matcher` — matches features between
   images (GPU if enabled).
3. `mapper` — incremental sparse SfM; writes `database.db` and `sparse/0`.
4. `image_undistorter` — undistorts images using the sparse model; writes
   `dense/` workspace.
5. `patch_match_stereo` — computes depth maps per image pair; writes
   `dense/stereo/depth_maps` and `dense/stereo/normal_maps`.
6. `stereo_fusion` — fuses depth maps into `dense/fused.ply` (dense point
   cloud). On Windows 4.2.1 the process may crash at shutdown after writing
   the file; if `fused.ply` exists as a non-empty file, the step succeeded.
7. `poisson_mesher` — reconstructs a mesh from `fused.ply`; writes
   `dense/meshed-poisson.ply`.

Run steps 1–3 (sparse only) first. Add `--dense` only once the sparse
reconstruction looks reasonable.

## Visualizing the sparse SfM model

COLMAP's sparse output lives in `sparse/0/` as binary files
(`cameras.bin`, `images.bin`, `points3D.bin`). To view the 3D points:

### Convert the sparse model to PLY (only points)

COLMAP's `model_converter --output_type PLY` exports camera frustums as
triangles in addition to points. To get a points-only PLY:

1. Convert to PLY (binary):
   ```powershell
   colmap model_converter `
     --input_path data/derived/colmap/run01/sparse/0 `
     --output_path data/derived/colmap/run01/sparse/model.ply `
     --output_type PLY
   ```
2. Keep only the point vertices (drop camera frustums):
   ```powershell
   python export_points_only.py `
     --input data/derived/colmap/run01/sparse/model.ply `
     --output data/derived/colmap/run01/sparse/0_points_only.ply
   ```
   The repository includes `export_points_only.py` which parses a binary COLMAP
   PLY and writes a points-only ASCII PLY (no element `face`, no camera
   frustum triangles).

3. Open `0_points_only.ply` in MeshLab, CloudCompare or Blender. Because the
   file has only a `vertex` element (no `face` element), it renders as a pure
   point cloud without triangles.

### Convert to text for inspection

```powershell
colmap model_converter `
  --input_path data/derived/colmap/run01/sparse/0 `
  --output_path data/derived/colmap/run01/sparse/text `
  --output_type TXT
```

This writes `cameras.txt`, `images.txt`, `points3D.txt` readable in any editor.
On Windows 4.2.1 the text converter may crash on shutdown after writing; if the
`text/` directory contains the `.txt` files, the step succeeded.

### Generate a dense 3D mesh

After the dense pipeline, `dense/fused.ply` is a dense point cloud and
`dense/meshed-poisson.ply` is a textured-ready triangular mesh. Open either in
MeshLab/CloudCompare/Blender. To prepare a game-ready GLB, see
`docs/22-game-asset-preparation.md`.

## Quality benchmarks — sparse SfM reference case (walk_001)

The following figures come from a real end-to-end run of `colmap-from-session`
on `data/raw/session_20261211` (23 high-resolution keyframes, Vivo V2109 rear
camera, 4080×3060 JPEG, OPENCV measured calibration, sequential matching, GPU
enabled, `data/derived/colmap/walk_001`). They are provided as a reference for
what to expect from a first sparse SfM walk, not as acceptance thresholds.

### Model summary

| Metric | Value |
|---|---|
| Points (3D vertices) | 6,351 |
| Faces (triangles) | 0 — pure point cloud, no mesh |
| Out-of-range / NaN / Inf coordinates | 0 / 6,351 |
| Keyframes registered in incremental SfM | 20 / 23 |
| Calibration | measured (checkerboard), RMS 1.039 px |
| Per-point color | RGB assigned from source images, full 0–255 range |
| Scale / georeference | arbitrary — not assignable to EPSG:25830 |

### Spatial distribution (COLMAP arbitrary units)

| Axis | Min | Max | Mean | Std dev | Span |
|---|---|---|---|---|---|
| X | -2.445 | 4.793 | 1.150 | 1.109 | 7.238 |
| Y | -0.912 | 1.146 | 0.279 | 0.457 | 2.058 |
| Z | -3.284 | 9.179 | 3.894 | 2.650 | 12.463 |

The Z axis has the largest dynamic range, which is typical of monocular SfM
along a walk: depth varies more than lateral position as the camera moves
past a textured facade.

### Coverage and warnings

The mapper registered 20 of the 23 keyframes. The last two registered images
(#20 and #21) observed only 72 and 39 points respectively, suggesting reduced
overlap at the end of the walk; those frames contribute little to the model
and can be dropped in a re-run without loss.

The bridge report lists three warnings to keep in mind:

- **Focus breathing:** focus distance changes substantially across keyframes,
  which may reduce multi-view consistency.
- **Camera2 timestamp source is UNKNOWN:** image-only SfM is not blocked, but
  camera/IMU/GNSS temporal fusion remains blocked.
- **Arbitrary scale:** the sparse model has no metric scale and is not
  georeferenced. Do not assign EPSG:25830 or merge it directly with PNOA /
  airborne data without an independent alignment step.

### Next steps

For a denser model and a triangular mesh, run the dense pipeline
(`--dense`) whose final output is `dense/meshed-poisson.ply`, or execute the
steps manually (`image_undistorter`, `patch_match_stereo`, `stereo_fusion`,
`poisson_mesher`) as described above. For a points-only PLY free of camera
frustum triangles, see **Visualizing the sparse SfM model**.

## Critical geometric caveats

COLMAP's monocular reconstruction has a similarity-transform gauge freedom:
without metric constraints, global scale and geographic orientation/position
are not established. Do not assign EPSG:25830 to the raw sparse model. Camera
poses must be converted with explicit convention handling, aligned using
independent controls/GNSS or compatible reference geometry, and validated on
held-out checkpoints. Do not align a facade cloud to airborne roof/ground data
with unconstrained ICP.

## Limitations of the wrapper

The wrapper executes COLMAP commands and stops on the first failure. It does
not yet import camera/IMU calibration, use GNSS priors, export trajectory
covariance, run loop closure, merge multiple sessions, perform georeferencing,
or create a fused UrbanMap tile. Dense output and GPU support must be tested on
the actual workstation and COLMAP build.
