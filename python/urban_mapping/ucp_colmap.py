"""Prepare and run COLMAP from an immutable Urban Capture Package (UCP).

The bridge copies selected keyframes into a separate workspace and never edits
UCP source data. Without an explicit calibration file it seeds COLMAP from the
phone's physical camera metadata when possible, but labels that seed as an
estimate (not a calibration). Metric scale and georeferencing remain outside
this sparse-SfM bridge.
"""
from __future__ import annotations

import csv
import json
import math
import shutil
import statistics
from pathlib import Path
from typing import Any

from .colmap_pipeline import build_colmap_plan, run_colmap_plan, write_plan
from .session_analysis import _read_jpeg_dimensions, _safe_package_file
from .ucp import validate_session

SUPPORTED_MODELS = {"SIMPLE_RADIAL", "PINHOLE", "OPENCV"}


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def _fmt(value: float) -> str:
    return format(float(value), ".10g")


def _calibration_path(root: Path, manifest: dict[str, Any], override: Path | None) -> Path | None:
    if override is not None:
        candidate = override.expanduser().resolve(strict=True)
        if not candidate.is_file():
            raise ValueError("camera calibration override must be a regular file")
        return candidate
    calibration = manifest.get("calibration") or {}
    declared = calibration.get("camera_intrinsics") if isinstance(calibration, dict) else None
    if isinstance(declared, str) and declared:
        return _safe_package_file(root, declared)
    default = root / "calibration" / "camera_intrinsics.json"
    return default if default.is_file() else None


def _calibrated_camera(
    calibration_path: Path, image_size: tuple[int, int], expected_camera_id: str
) -> dict[str, Any]:
    payload = _read_json(calibration_path)
    if payload.get("schema_version") != "1.0.0":
        raise ValueError("camera intrinsics schema_version must be 1.0.0")
    calibration_camera_id = payload.get("camera_id")
    if calibration_camera_id is None or str(calibration_camera_id) != expected_camera_id:
        raise ValueError(
            f"Calibration camera_id {calibration_camera_id!r} does not match captured camera_id {expected_camera_id}"
        )
    width = payload.get("image_width")
    height = payload.get("image_height")
    if (width, height) != image_size:
        raise ValueError(
            f"Calibration resolution {width}x{height} does not match captured JPEGs "
            f"{image_size[0]}x{image_size[1]}; rescale calibration explicitly instead of guessing"
        )
    model = payload.get("camera_model")
    if model not in SUPPORTED_MODELS:
        raise ValueError(f"Unsupported calibrated COLMAP camera model: {model}")
    intrinsics = payload.get("intrinsics")
    if not isinstance(intrinsics, dict):
        raise ValueError("camera calibration must contain an intrinsics object")
    fx = float(intrinsics.get("fx_px", 0))
    fy = float(intrinsics.get("fy_px", 0))
    cx = float(intrinsics.get("cx_px", 0))
    cy = float(intrinsics.get("cy_px", 0))
    if not all(math.isfinite(v) and v > 0 for v in (fx, fy)):
        raise ValueError("calibrated focal lengths must be finite and positive")
    if not (math.isfinite(cx) and math.isfinite(cy) and 0 <= cx < width and 0 <= cy < height):
        raise ValueError("calibrated principal point must lie inside the image")
    if model == "PINHOLE":
        params = [fx, fy, cx, cy]
    elif model == "SIMPLE_RADIAL":
        if abs(fx - fy) / max(fx, fy) > 0.03:
            raise ValueError("SIMPLE_RADIAL requires nearly equal fx/fy; use OPENCV for anisotropic calibration")
        params = [(fx + fy) * 0.5, cx, cy, float(intrinsics.get("k1", 0.0))]
    else:
        params = [
            fx, fy, cx, cy,
            float(intrinsics.get("k1", 0.0)),
            float(intrinsics.get("k2", 0.0)),
            float(intrinsics.get("p1", 0.0)),
            float(intrinsics.get("p2", 0.0)),
        ]
    if not all(math.isfinite(float(value)) for value in params):
        raise ValueError("camera calibration parameters must be finite")
    rms = payload.get("rms_reprojection_error_px")
    if rms is not None and (not isinstance(rms, (int, float)) or not math.isfinite(rms) or rms < 0):
        raise ValueError("rms_reprojection_error_px must be a finite non-negative number")
    return {
        "camera_model": model,
        "camera_params": ",".join(_fmt(v) for v in params),
        "calibration_source": str(calibration_path),
        "calibration_status": "measured_calibration",
        "calibration_rms_reprojection_error_px": rms,
        "refine_calibration": False,
    }


def _device_profile_seed(
    root: Path,
    camera_id: str,
    image_size: tuple[int, int],
    frames: list[dict[str, Any]],
) -> dict[str, Any] | None:
    profile_path = root / "calibration" / "device_info.json"
    if not profile_path.is_file():
        return None
    try:
        profile = _read_json(profile_path)
        camera_list = profile.get("cameras", [])
        camera = next(
            item for item in camera_list
            if str(item.get("camera_id")) == camera_id and item.get("lens_facing") == "back"
        )
        sensor_size = camera["physical_sensor_size_mm"]
        active = camera["active_array"]
        sensor_width = float(sensor_size["width_mm"])
        sensor_height = float(sensor_size["height_mm"])
        active_width = float(active["right"] - active["left"])
        active_height = float(active["bottom"] - active["top"])
        if min(sensor_width, sensor_height, active_width, active_height) <= 0:
            return None
        focal_samples = [
            float(frame["focal_length_mm"]) for frame in frames
            if isinstance(frame.get("focal_length_mm"), (int, float))
            and math.isfinite(float(frame["focal_length_mm"]))
            and float(frame["focal_length_mm"]) > 0
        ]
        if not focal_samples:
            focal_samples = [
                float(value) for value in camera.get("focal_lengths_mm", [])
                if isinstance(value, (int, float)) and math.isfinite(float(value)) and float(value) > 0
            ]
        if not focal_samples:
            return None
        focal_mm = statistics.median(focal_samples)

        crop_signatures = set()
        for frame in frames:
            crop = frame.get("crop_region")
            if isinstance(crop, dict):
                crop_signatures.add((crop.get("left"), crop.get("top"), crop.get("right"), crop.get("bottom")))
        if len(crop_signatures) > 1:
            return None
        if crop_signatures:
            left, top, right, bottom = next(iter(crop_signatures))
            crop_width = float(right - left)
            crop_height = float(bottom - top)
        else:
            crop_width, crop_height = active_width, active_height
        if min(crop_width, crop_height) <= 0:
            return None

        width, height = image_size
        # Convert physical focal length and the reported active/crop sensor area
        # into pixel units. This is only an initial SfM seed: OEM crop/binning,
        # focus breathing and distortion still require empirical calibration.
        physical_crop_width = sensor_width * crop_width / active_width
        physical_crop_height = sensor_height * crop_height / active_height
        fx = focal_mm * width / physical_crop_width
        fy = focal_mm * height / physical_crop_height
        f = math.sqrt(fx * fy)
        cx, cy = (width - 1) * 0.5, (height - 1) * 0.5
        return {
            "camera_model": "SIMPLE_RADIAL",
            "camera_params": ",".join(_fmt(v) for v in (f, cx, cy, 0.0)),
            "calibration_source": "calibration/device_info.json + frame TotalCaptureResult",
            "calibration_status": "approximate_device_physical_seed_not_calibrated",
            "focal_length_mm_median": focal_mm,
            "estimated_fx_px": fx,
            "estimated_fy_px": fy,
            "refine_calibration": True,
        }
    except (OSError, KeyError, StopIteration, TypeError, ValueError, json.JSONDecodeError):
        return None


def prepare_ucp_for_colmap(
    session_dir: Path,
    workspace: Path,
    *,
    allow_incomplete: bool = False,
    include_tracking: bool = False,
    camera_model: str = "SIMPLE_RADIAL",
    calibration_file: Path | None = None,
    matching: str = "sequential",
    use_gpu: bool = True,
    dense: bool = False,
    min_frames: int = 3,
) -> dict[str, Any]:
    """Copy valid UCP keyframes to a COLMAP workspace and write a reproducible plan."""
    if min_frames < 3:
        raise ValueError("min_frames must be at least 3 for sparse structure-from-motion")
    if camera_model not in SUPPORTED_MODELS:
        raise ValueError(f"Unsupported fallback camera model: {camera_model}")
    if matching not in {"sequential", "exhaustive"}:
        raise ValueError("matching must be sequential or exhaustive")
    if dense and not use_gpu:
        raise ValueError("Dense COLMAP stereo is configured to require GPU acceleration")

    root = session_dir.expanduser().resolve(strict=True)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("session_dir must be a real UCP directory")
    validation = validate_session(root)
    if not validation.valid:
        details = "; ".join(f"{issue.code}: {issue.message}" for issue in validation.errors[:5])
        raise ValueError(f"UCP validation failed: {details}")
    manifest = _read_json(root / "manifest.json")
    session_status = manifest.get("session", {}).get("status")
    if session_status == "recording":
        raise ValueError("UCP session is still recording; stop and export it before COLMAP processing")
    if session_status != "closed" and not (allow_incomplete and session_status == "incomplete"):
        raise ValueError("COLMAP requires a closed UCP; pass allow_incomplete only for recovery diagnostics")

    index = _read_json(_safe_package_file(root, "metadata/frame_index.json"))
    all_frames = index.get("frames", [])
    if not isinstance(all_frames, list):
        raise ValueError("frame index frames must be an array")
    selected = [
        frame for frame in all_frames
        if isinstance(frame, dict) and frame.get("kind") in (
            {"keyframe", "tracking_and_keyframe", "tracking"} if include_tracking
            else {"keyframe", "tracking_and_keyframe"}
        )
    ]
    if len(selected) < min_frames:
        if not include_tracking:
            tracking_count = sum(1 for frame in all_frames if isinstance(frame, dict) and frame.get("kind") == "tracking")
            raise ValueError(
                f"Only {len(selected)} keyframes are available; at least {min_frames} are required. "
                f"There are {tracking_count} tracking frames. Use --include-tracking only if these are distinct, useful views."
            )
        raise ValueError(f"Only {len(selected)} usable frames are available; at least {min_frames} are required")

    timestamp_key = "camera_timestamp_ns" if all("camera_timestamp_ns" in f for f in selected) else "timestamp_monotonic_ns"
    if not all(isinstance(frame.get(timestamp_key), int) and not isinstance(frame.get(timestamp_key), bool)
               for frame in selected):
        raise ValueError(f"Selected frames do not contain a valid {timestamp_key}")
    selected.sort(key=lambda frame: frame[timestamp_key])

    camera_ids = {str(frame.get("camera_id")) for frame in selected}
    if len(camera_ids) != 1:
        raise ValueError(f"Single-camera COLMAP bridge requires one camera_id; found {sorted(camera_ids)}")
    camera_id = next(iter(camera_ids))
    dimensions = {(int(frame.get("width", 0)), int(frame.get("height", 0))) for frame in selected}
    if len(dimensions) != 1 or any(min(size) <= 0 for size in dimensions):
        raise ValueError(f"All selected images must have identical positive dimensions; found {sorted(dimensions)}")
    image_size = next(iter(dimensions))
    orientations = {int(frame.get("jpeg_orientation_degrees", 0)) for frame in selected}
    if len(orientations) != 1 or next(iter(orientations)) != 0:
        raise ValueError(
            "This bridge expects sensor-native JPEG pixels with jpeg_orientation_degrees=0. "
            "Normalize orientations explicitly before processing mixed-rotation data."
        )
    crop_signatures = {
        tuple(frame["crop_region"].get(k) for k in ("left", "top", "right", "bottom"))
        for frame in selected if isinstance(frame.get("crop_region"), dict)
    }
    if len(crop_signatures) > 1:
        raise ValueError("Camera2 crop region changes across frames; a single-camera intrinsics model is not valid")

    # Validate all image payloads and derive camera parameters before creating
    # the output directory. Failed preparation must not leave a half-built
    # workspace that looks ready to run.
    mapping_rows: list[dict[str, Any]] = []
    copy_pairs: list[tuple[Path, Path]] = []
    seen_hashes: dict[str, str] = {}
    missing_capture_results = 0
    focus_values: list[float] = []
    for ordinal, frame in enumerate(selected, start=1):
        relative = frame.get("relative_path")
        if not isinstance(relative, str) or not relative:
            raise ValueError("Each selected frame must declare a relative_path")
        source = _safe_package_file(root, relative)
        if source.suffix.lower() not in {".jpg", ".jpeg"}:
            raise ValueError(f"COLMAP image must be JPEG: {relative}")
        record_size = (int(frame["width"]), int(frame["height"]))
        actual_size = _read_jpeg_dimensions(source)
        if actual_size != record_size:
            raise ValueError(f"JPEG dimensions for {relative} are {actual_size}, frame index declares {record_size}")
        digest = str(frame.get("sha256", "")).lower()
        if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
            raise ValueError(f"Frame {relative} does not declare a valid SHA-256")
        if digest in seen_hashes:
            raise ValueError(f"Duplicate image payload: {relative} duplicates {seen_hashes[digest]}")
        seen_hashes[digest] = str(relative)
        name = f"image_{ordinal:06d}.jpg"
        copy_pairs.append((source, Path(name)))
        if not frame.get("capture_result_available", False):
            missing_capture_results += 1
        focus = frame.get("focus_distance_diopters")
        if isinstance(focus, (int, float)) and math.isfinite(float(focus)):
            focus_values.append(float(focus))
        mapping_rows.append({
            "image_name": name,
            "frame_id": frame.get("frame_id"),
            "ucp_relative_path": relative,
            "camera_timestamp_ns": frame.get(timestamp_key),
            "camera_clock_domain": frame.get("clock_domain"),
            "camera_timestamp_source": frame.get("camera_timestamp_source"),
            "focal_length_mm": frame.get("focal_length_mm"),
            "focus_distance_diopters": focus,
            "capture_result_available": frame.get("capture_result_available"),
        })

    calibration_path = _calibration_path(root, manifest, calibration_file)
    if calibration_path is not None:
        camera = _calibrated_camera(calibration_path, image_size, camera_id)
    else:
        camera = _device_profile_seed(root, camera_id, image_size, selected) or {
            "camera_model": camera_model,
            "camera_params": None,
            "calibration_source": None,
            "calibration_status": "uncalibrated_colmap_initialization",
            "refine_calibration": True,
        }
        if camera.get("calibration_status") == "uncalibrated_colmap_initialization":
            camera["camera_model"] = camera_model
    if dense and not use_gpu:
        raise ValueError("Dense COLMAP stereo is configured to require GPU acceleration")

    output = workspace.expanduser().absolute()
    if output.exists():
        if output.is_symlink() or not output.is_dir():
            raise ValueError("workspace must be a regular directory, not a symlink or file")
        if any(output.iterdir()):
            raise FileExistsError(f"COLMAP workspace is not empty: {output}")
        created_output = False
    else:
        output.mkdir(parents=True, exist_ok=False)
        created_output = True
    images_dir = output / "images"
    try:
        images_dir.mkdir()
        for source, relative_destination in copy_pairs:
            shutil.copyfile(source, images_dir / relative_destination)

        commands = build_colmap_plan(
            images_dir,
            output,
            camera_model=camera["camera_model"],
            single_camera=True,
            matching=matching,
            dense=dense,
            use_gpu=use_gpu,
            camera_params=camera.get("camera_params"),
            refine_calibration=bool(camera.get("refine_calibration", True)),
        )
        write_plan(output / "colmap_plan.json", commands)
        with (output / "frame_mapping.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(mapping_rows[0].keys()))
            writer.writeheader()
            writer.writerows(mapping_rows)

        warnings = []
        if camera["calibration_status"] != "measured_calibration":
            warnings.append("No measured checkerboard/Charuco intrinsics were supplied. COLMAP camera parameters are estimates/initial seeds only.")
        if missing_capture_results:
            warnings.append(f"{missing_capture_results} selected frame(s) have no paired TotalCaptureResult metadata.")
        if len(focus_values) >= 2 and max(focus_values) - min(focus_values) > 0.5:
            warnings.append("Focus distance changes substantially across keyframes; focus breathing may reduce multi-view consistency.")
        camera_sources = sorted({str(frame.get("camera_timestamp_source", "unknown")) for frame in selected})
        if "unknown" in camera_sources:
            warnings.append("Camera2 timestamp source is UNKNOWN. This does not block image-only SfM, but camera/IMU/GNSS temporal fusion remains blocked.")
        warnings.append("Sparse SfM output has arbitrary scale and is not georeferenced by this bridge.")

        report = {
            "bridge_schema_version": "1.0.0",
            "ucp_session_id": manifest.get("session", {}).get("session_id"),
            "ucp_status": session_status,
            "ucp_version": manifest.get("ucp_version"),
            "input_session": str(root),
            "workspace": str(output),
            "selected_frame_count": len(selected),
            "selected_frame_kinds": sorted({str(frame.get("kind")) for frame in selected}),
            "image_size": {"width": image_size[0], "height": image_size[1]},
            "camera_id": camera_id,
            "camera_model": camera["camera_model"],
            "camera_parameters_seed": camera.get("camera_params"),
            "calibration_status": camera["calibration_status"],
            "calibration_source": camera.get("calibration_source"),
            "calibration_rms_reprojection_error_px": camera.get("calibration_rms_reprojection_error_px"),
            "focal_length_mm_median": camera.get("focal_length_mm_median"),
            "estimated_fx_px": camera.get("estimated_fx_px"),
            "estimated_fy_px": camera.get("estimated_fy_px"),
            "matching": matching,
            "dense_requested": dense,
            "gpu_requested": use_gpu,
            "commands": commands,
            "warnings": warnings,
        }
        (output / "colmap_bridge_report.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8", newline="\n"
        )
        return report
    except Exception:
        if created_output:
            shutil.rmtree(output, ignore_errors=True)
        else:
            shutil.rmtree(images_dir, ignore_errors=True)
            for generated in ("colmap_plan.json", "frame_mapping.csv", "colmap_bridge_report.json"):
                path = output / generated
                if path.exists() and path.is_file():
                    path.unlink()
        raise


def execute_prepared_colmap(workspace: Path, *, executable: str = "colmap", dry_run: bool = False) -> dict[str, Any]:
    """Execute a previously prepared plan and save bounded command diagnostics."""
    root = workspace.expanduser().resolve(strict=True)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("workspace must be a regular directory")
    plan_path = root / "colmap_plan.json"
    if not plan_path.is_file():
        raise FileNotFoundError("colmap_plan.json is missing; prepare the UCP workspace first")
    plan = _read_json(plan_path)
    commands = plan.get("commands")
    if not isinstance(commands, list) or not commands:
        raise ValueError("colmap_plan.json has no command list")
    results = run_colmap_plan(commands, executable=executable, dry_run=dry_run)
    report_path = root / "colmap_bridge_report.json"
    report = _read_json(report_path) if report_path.is_file() else {}
    report["execution"] = {
        "dry_run": dry_run,
        "status": "planned" if dry_run else "commands_completed",
        "steps": [
            {
                "status": item.get("status"),
                "returncode": item.get("returncode"),
                "command": item.get("command"),
                "stdout_tail": str(item.get("stdout", ""))[-2000:],
                "stderr_tail": str(item.get("stderr", ""))[-2000:],
            }
            for item in results
        ],
    }
    if not dry_run:
        sparse_model = root / "sparse" / "0"
        if not sparse_model.is_dir():
            report["execution"]["status"] = "commands_completed_without_sparse_model"
            report.setdefault("warnings", []).append("COLMAP commands returned successfully but sparse/0 was not produced; inspect mapper log and image overlap.")
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    return report
