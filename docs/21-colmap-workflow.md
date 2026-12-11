# 21 — COLMAP image reconstruction workflow

`scripts/run_colmap.py` orchestrates a reproducible COLMAP CLI pipeline from a
folder of images. It is independent of Android capture: a folder of suitable
images from any camera can be used to exercise the workstation pipeline.

## Requirements and input

- Install COLMAP and make `colmap` available on PATH.
- Put original images in a dedicated directory; do not resize or recompress the
  only copy. Keep capture order in filenames if using sequential matching.
- Prefer fixed focus/exposure and substantial overlap. Avoid motion blur,
  moving traffic/pedestrians and large viewpoint jumps.
- Supply camera calibration when known through a future calibration integration;
  the current wrapper only selects a COLMAP camera model and single-camera mode.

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
