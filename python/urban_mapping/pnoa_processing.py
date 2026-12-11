"""PDAL-backed PNOA processing plans and execution helpers.

The module never edits source LAS/LAZ files. Every operation writes to an
explicit derived-data destination and records the exact pipeline used.
PDAL is an optional external dependency; planning and unit tests need no PDAL.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any, Sequence


def _finite_positive(value: float, name: str) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite positive number")
    return value


def _validate_bounds(bounds: Sequence[float] | None) -> list[float] | None:
    if bounds is None:
        return None
    if len(bounds) != 6:
        raise ValueError("bounds must be xmin,ymin,zmin,xmax,ymax,zmax")
    values = [float(v) for v in bounds]
    if not all(math.isfinite(v) for v in values):
        raise ValueError("bounds must contain only finite numbers")
    if any(values[i] >= values[i + 3] for i in range(3)):
        raise ValueError("each minimum bound must be smaller than its maximum")
    return values


def _reader(path: Path) -> dict[str, Any]:
    candidate = path.expanduser().absolute()
    if candidate.is_symlink():
        raise ValueError("source must be a regular LAS/LAZ file, not a symlink")
    source = candidate.resolve(strict=True)
    if not source.is_file():
        raise ValueError("source must be a regular LAS/LAZ file, not a symlink")
    if source.suffix.lower() not in {".las", ".laz"}:
        raise ValueError("source extension must be .las or .laz")
    return {"type": "readers.las", "filename": str(source)}


def _reprojection_stage(target_epsg: int | None, source_srs: str | None) -> list[dict[str, Any]]:
    if target_epsg is None:
        if source_srs:
            raise ValueError("source_srs requires target_epsg")
        return []
    if target_epsg <= 0:
        raise ValueError("target_epsg must be positive")
    stage: dict[str, Any] = {"type": "filters.reprojection", "out_srs": f"EPSG:{target_epsg}"}
    if source_srs:
        stage["in_srs"] = source_srs
    return [stage]


def build_preview_pipeline(
    source: Path, destination: Path, *, voxel_size_m: float = 0.5,
    target_epsg: int | None = None, source_srs: str | None = None,
    bounds: Sequence[float] | None = None,
) -> dict[str, Any]:
    """Build a conservative XYZ PLY preview pipeline with voxel decimation."""
    voxel = _finite_positive(voxel_size_m, "voxel_size_m")
    bounds_values = _validate_bounds(bounds)
    output = destination.expanduser().absolute()
    if output.suffix.lower() != ".ply":
        raise ValueError("preview destination must use .ply")
    if output.exists():
        raise FileExistsError(f"refusing to overwrite preview: {output}")
    stages: list[dict[str, Any]] = [_reader(source)]
    stages.extend(_reprojection_stage(target_epsg, source_srs))
    if bounds_values:
        xmin, ymin, zmin, xmax, ymax, zmax = bounds_values
        stages.append({"type": "filters.crop", "bounds": f"([{xmin},{xmax}],[{ymin},{ymax}],[{zmin},{zmax}])"})
    stages.append({"type": "filters.voxelcenternearestneighbor", "cell": voxel})
    stages.append({"type": "writers.ply", "filename": str(output), "storage_mode": "little endian", "dims": "X,Y,Z"})
    return {"pipeline": stages}


def build_ground_dem_pipeline(
    source: Path, destination: Path, *, resolution_m: float = 0.5,
    target_epsg: int | None = None, source_srs: str | None = None,
    ground_class: int = 2,
) -> dict[str, Any]:
    """Build a raster DEM pipeline from LAS class 2 (ground) points."""
    resolution = _finite_positive(resolution_m, "resolution_m")
    if not 0 <= ground_class <= 255:
        raise ValueError("ground_class must be in [0,255]")
    output = destination.expanduser().absolute()
    if output.suffix.lower() not in {".tif", ".tiff"}:
        raise ValueError("DEM destination must use .tif or .tiff")
    if output.exists():
        raise FileExistsError(f"refusing to overwrite DEM: {output}")
    stages: list[dict[str, Any]] = [_reader(source)]
    stages.extend(_reprojection_stage(target_epsg, source_srs))
    stages.append({"type": "filters.range", "limits": f"Classification[{ground_class}:{ground_class}]"})
    stages.append({
        "type": "writers.gdal", "filename": str(output), "resolution": resolution,
        "output_type": "min", "dimension": "Z", "data_type": "float32",
        "nodata": -9999, "gdaldriver": "GTiff",
    })
    return {"pipeline": stages}


def build_split_pipeline(
    source: Path, output_pattern: Path, *, tile_size_m: float = 100.0,
    origin_x: float = 0.0, origin_y: float = 0.0,
    target_epsg: int | None = None, source_srs: str | None = None,
) -> dict[str, Any]:
    """Build a non-overlapping XY tile split into compressed LAZ outputs.

    PDAL's splitter creates point views. The `#` in the output filename is
    replaced by the generated view index; inspect the emitted bounds before
    assigning project tile IDs.
    """
    size = _finite_positive(tile_size_m, "tile_size_m")
    if not math.isfinite(origin_x) or not math.isfinite(origin_y):
        raise ValueError("splitter origins must be finite")
    pattern = output_pattern.expanduser().absolute()
    if "#" not in pattern.name or pattern.suffix.lower() != ".laz":
        raise ValueError("output pattern must be a .laz filename containing #, e.g. tile_#.laz")
    stages: list[dict[str, Any]] = [_reader(source)]
    stages.extend(_reprojection_stage(target_epsg, source_srs))
    stages.append({"type": "filters.splitter", "length": size, "origin_x": float(origin_x), "origin_y": float(origin_y)})
    stages.append({"type": "writers.las", "filename": str(pattern), "compression": True})
    return {"pipeline": stages}


def run_pdal_pipeline(pipeline: dict[str, Any], *, pdal_executable: str = "pdal", log_path: Path | None = None) -> dict[str, Any]:
    """Run a PDAL pipeline JSON via its CLI and optionally save stdout/stderr."""
    executable = shutil.which(pdal_executable)
    if not executable:
        raise RuntimeError(f"PDAL executable not found: {pdal_executable}; install PDAL and add it to PATH")
    # Pipeline files are created beside their outputs so temporary data stays on
    # the same filesystem and can be cleaned deterministically.
    output_names = [Path(stage["filename"]) for stage in pipeline["pipeline"] if stage.get("type", "").startswith("writers.") and "filename" in stage]
    if not output_names:
        raise ValueError("pipeline has no output filename")
    parent = output_names[0].parent
    parent.mkdir(parents=True, exist_ok=True)
    if any(path.parent != parent for path in output_names):
        raise ValueError("all outputs in one PDAL pipeline must share a parent directory")
    for path in output_names:
        if "#" in path.name:
            if list(path.parent.glob(path.name.replace("#", "*"))):
                raise FileExistsError(f"refusing to overwrite existing split tile matching: {path}")
        elif path.exists():
            raise FileExistsError(f"refusing to overwrite PDAL output: {path}")
    import tempfile
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json", prefix=".pdal-", dir=parent, delete=False) as handle:
        json.dump(pipeline, handle, indent=2)
        pipeline_file = Path(handle.name)
    try:
        completed = subprocess.run([executable, "pipeline", str(pipeline_file)], text=True, capture_output=True, check=False)
        if log_path:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(completed.stdout + "\n--- STDERR ---\n" + completed.stderr, encoding="utf-8")
        if completed.returncode != 0:
            raise RuntimeError(f"PDAL pipeline failed ({completed.returncode}): {completed.stderr.strip() or completed.stdout.strip()}")
        missing = [str(path) for path in output_names if "#" not in path.name and not path.is_file()]
        if missing:
            raise RuntimeError("PDAL reported success but expected output is missing: " + ", ".join(missing))
        return {"returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr,
                "pipeline_file": str(pipeline_file)}
    finally:
        pipeline_file.unlink(missing_ok=True)
