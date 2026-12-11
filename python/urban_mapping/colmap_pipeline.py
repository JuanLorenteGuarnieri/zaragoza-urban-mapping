"""Reproducible COLMAP command planning/execution for offline image sets.

This orchestrates the external COLMAP CLI. It does not claim metric scale or
georeferencing; those require calibration/control constraints and validation.
"""
from __future__ import annotations
import json
import shutil
import subprocess
from pathlib import Path
from typing import Sequence


def build_colmap_plan(
    image_dir: Path, workspace: Path, *, camera_model: str = "OPENCV",
    single_camera: bool = True, matching: str = "sequential", dense: bool = False,
    use_gpu: bool = True,
) -> list[list[str]]:
    candidate = image_dir.expanduser().absolute()
    if candidate.is_symlink():
        raise ValueError("image_dir must be a regular directory, not a symlink")
    images = candidate.resolve(strict=True)
    if not images.is_dir():
        raise ValueError("image_dir must be a regular directory, not a symlink")
    supported = {"SIMPLE_RADIAL", "RADIAL", "OPENCV", "FULL_OPENCV", "OPENCV_FISHEYE", "SIMPLE_RADIAL_FISHEYE"}
    if camera_model not in supported:
        raise ValueError(f"unsupported COLMAP camera model: {camera_model}")
    if matching not in {"sequential", "exhaustive"}:
        raise ValueError("matching must be sequential or exhaustive")
    if dense and not use_gpu:
        raise ValueError("COLMAP PatchMatch dense reconstruction requires a supported GPU build")
    image_files=[p for p in images.rglob("*") if p.is_file() and p.suffix.lower() in {".jpg",".jpeg",".png",".tif",".tiff"}]
    if not image_files:
        raise ValueError("image_dir contains no supported image files")
    root = workspace.expanduser().absolute()
    database = root / "database.db"
    sparse = root / "sparse"
    dense_root = root / "dense"
    gpu = "1" if use_gpu else "0"
    commands = [
        ["colmap", "feature_extractor", "--database_path", str(database), "--image_path", str(images),
         "--ImageReader.camera_model", camera_model, "--ImageReader.single_camera", "1" if single_camera else "0",
         "--SiftExtraction.use_gpu", gpu],
        ["colmap", f"{matching}_matcher", "--database_path", str(database), "--SiftMatching.use_gpu", gpu],
        ["colmap", "mapper", "--database_path", str(database), "--image_path", str(images), "--output_path", str(sparse)],
    ]
    if dense:
        commands.extend([
            ["colmap", "image_undistorter", "--image_path", str(images), "--input_path", str(sparse / "0"),
             "--output_path", str(dense_root), "--output_type", "COLMAP"],
            ["colmap", "patch_match_stereo", "--workspace_path", str(dense_root), "--workspace_format", "COLMAP",
             "--PatchMatchStereo.geom_consistency", "true", "--PatchMatchStereo.gpu_index", "-1" if use_gpu else "-1"],
            ["colmap", "stereo_fusion", "--workspace_path", str(dense_root), "--workspace_format", "COLMAP",
             "--input_type", "geometric", "--output_path", str(dense_root / "fused.ply")],
            ["colmap", "poisson_mesher", "--input_path", str(dense_root / "fused.ply"),
             "--output_path", str(dense_root / "meshed-poisson.ply")],
        ])
    return commands


def run_colmap_plan(commands: Sequence[Sequence[str]], *, executable: str = "colmap", dry_run: bool = False) -> list[dict[str, object]]:
    resolved = shutil.which(executable)
    if not dry_run and not resolved:
        raise RuntimeError(f"COLMAP executable not found: {executable}; install COLMAP and add it to PATH")
    results: list[dict[str, object]] = []
    for original in commands:
        command = list(original)
        if command[0] == "colmap":
            command[0] = resolved or executable
        results.append({"command": command, "status": "planned"})
        if dry_run:
            continue
        completed = subprocess.run(command, text=True, capture_output=True, check=False)
        results[-1] = {"command": command, "status": "ok" if completed.returncode == 0 else "failed",
                       "returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr}
        if completed.returncode != 0:
            raise RuntimeError(f"COLMAP step failed ({completed.returncode}): {' '.join(command)}\n{completed.stderr[-4000:]}")
    return results


def write_plan(path: Path, commands: Sequence[Sequence[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"commands": [list(c) for c in commands]}, indent=2) + "\n", encoding="utf-8")
