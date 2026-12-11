"""Checkerboard-based camera intrinsics calibration for UrbanCapture JPEGs.

This produces an external calibration JSON. It never writes into an existing
UCP package, because doing so would invalidate that package's checksum ledger.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _load_cv2():
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
    except ImportError as exc:  # pragma: no cover - depends on optional runtime dependency
        raise RuntimeError(
            "Camera calibration requires OpenCV and NumPy. Install requirements-calibration.txt."
        ) from exc
    return cv2, np


def calibrate_checkerboard(
    image_dir: Path,
    *,
    columns: int = 9,
    rows: int = 6,
    square_size_mm: float = 25.0,
    camera_id: str = "0",
    minimum_views: int = 10,
    max_images: int = 200,
) -> dict[str, Any]:
    """Calibrate intrinsics from checkerboard JPEG/PNG images of one camera mode."""
    if columns < 3 or rows < 3:
        raise ValueError("checkerboard columns and rows must both be at least 3 inner corners")
    if not math.isfinite(square_size_mm) or square_size_mm <= 0:
        raise ValueError("square_size_mm must be finite and positive")
    if minimum_views < 6:
        raise ValueError("minimum_views must be at least 6; 10 or more is recommended")
    if max_images < minimum_views:
        raise ValueError("max_images must be greater than or equal to minimum_views")

    root = image_dir.expanduser().resolve(strict=True)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("image_dir must be a regular directory, not a symlink")
    image_paths = sorted(
        path for path in root.iterdir()
        if path.is_file() and not path.is_symlink() and path.suffix.lower() in {".jpg", ".jpeg", ".png"}
    )[:max_images]
    if len(image_paths) < minimum_views:
        raise ValueError(
            f"Found only {len(image_paths)} candidate images; at least {minimum_views} are required"
        )

    cv2, np = _load_cv2()
    pattern = (columns, rows)
    object_template = np.zeros((rows * columns, 3), dtype=np.float32)
    object_template[:, :2] = np.mgrid[0:columns, 0:rows].T.reshape(-1, 2)
    object_template[:, :2] *= float(square_size_mm)
    subpixel_criteria = (
        cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER,
        40,
        1e-4,
    )
    flags = cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE

    object_points: list[Any] = []
    image_points: list[Any] = []
    image_size: tuple[int, int] | None = None
    accepted_images: list[str] = []
    rejected_images: list[dict[str, str]] = []

    for path in image_paths:
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            rejected_images.append({"path": path.name, "reason": "OpenCV could not decode image"})
            continue
        height, width = image.shape[:2]
        current_size = (int(width), int(height))
        if image_size is None:
            image_size = current_size
        elif current_size != image_size:
            rejected_images.append({
                "path": path.name,
                "reason": f"resolution {width}x{height} differs from first accepted resolution {image_size[0]}x{image_size[1]}",
            })
            continue
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        found, corners = cv2.findChessboardCorners(gray, pattern, flags)
        if not found or corners is None:
            rejected_images.append({"path": path.name, "reason": "checkerboard inner corners not found"})
            continue
        refined = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1), subpixel_criteria)
        if refined is None or len(refined) != rows * columns:
            rejected_images.append({"path": path.name, "reason": "corner refinement failed"})
            continue
        object_points.append(object_template.copy())
        image_points.append(refined)
        accepted_images.append(path.name)

    if image_size is None:
        raise ValueError("No readable calibration images were found")
    if len(object_points) < minimum_views:
        raise ValueError(
            f"Only {len(object_points)} images contain a usable {columns}x{rows} checkerboard; "
            f"at least {minimum_views} views are required. Rejected: {len(rejected_images)}"
        )

    # Fix k3 to zero so the resulting distortion model maps exactly to COLMAP's
    # eight-parameter OPENCV model (k1, k2, p1, p2). This avoids silently
    # dropping a calibrated third radial term during import.
    calibration_flags = cv2.CALIB_FIX_K3
    rms, camera_matrix, distortion, rotations, translations = cv2.calibrateCamera(
        object_points,
        image_points,
        image_size,
        None,
        None,
        flags=calibration_flags,
    )
    if not math.isfinite(float(rms)) or camera_matrix is None or distortion is None:
        raise RuntimeError("OpenCV returned an invalid calibration result")
    fx, fy = float(camera_matrix[0, 0]), float(camera_matrix[1, 1])
    cx, cy = float(camera_matrix[0, 2]), float(camera_matrix[1, 2])
    distortion_values = np.asarray(distortion).reshape(-1).tolist()
    if len(distortion_values) < 4:
        raise RuntimeError(f"OpenCV returned only {len(distortion_values)} distortion coefficients")
    k1, k2, p1, p2 = (float(value) for value in distortion_values[:4])
    if not all(math.isfinite(value) for value in (fx, fy, cx, cy, k1, k2, p1, p2)):
        raise RuntimeError("OpenCV produced non-finite intrinsics")

    per_view_errors: list[float] = []
    for points_3d, points_2d, rotation, translation in zip(object_points, image_points, rotations, translations):
        projected, _ = cv2.projectPoints(points_3d, rotation, translation, camera_matrix, distortion)
        error = cv2.norm(points_2d, projected, cv2.NORM_L2) / max(1, len(projected)) ** 0.5
        per_view_errors.append(float(error))

    warnings = []
    if rms > 1.5:
        warnings.append("RMS reprojection error exceeds 1.5 px; inspect checkerboard detections and image sharpness.")
    if len(accepted_images) < 12:
        warnings.append("Calibration uses fewer than 12 views; consider adding more tilted and edge-of-frame poses.")
    if len(rejected_images) > len(accepted_images):
        warnings.append("More calibration images were rejected than accepted; review the board visibility and exposure.")

    return {
        "schema_version": "1.0.0",
        "camera_id": str(camera_id),
        "image_width": image_size[0],
        "image_height": image_size[1],
        "camera_model": "OPENCV",
        "intrinsics": {
            "fx_px": fx,
            "fy_px": fy,
            "cx_px": cx,
            "cy_px": cy,
            "k1": k1,
            "k2": k2,
            "p1": p1,
            "p2": p2,
        },
        "calibration_method": "OpenCV checkerboard calibrateCamera; k3 fixed to zero",
        "calibration_target": f"checkerboard inner corners {columns}x{rows}; square={square_size_mm:g} mm",
        "rms_reprojection_error_px": float(rms),
        "calibration_image_count": len(accepted_images),
        "calibration_images": accepted_images,
        "rejected_images": rejected_images,
        "per_view_reprojection_error_px": per_view_errors,
        "max_per_view_reprojection_error_px": max(per_view_errors) if per_view_errors else None,
        "calibrated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "focus_mode": "unknown; reproduce the capture app focus/zoom configuration",
        "notes": (
            "Measured calibration for the exact JPEG resolution and camera output mode. "
            "Keep focal length/zoom and focus behavior consistent during mapping; inspect per-view errors. "
            "Do not treat this calibration as valid for another resolution, camera ID, crop region or lens."
        ),
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Calibrate UrbanCapture camera intrinsics from checkerboard images")
    parser.add_argument("image_dir", type=Path, help="directory of checkerboard images captured using the same camera mode")
    parser.add_argument("output", type=Path, help="external JSON output path; do not write into a finalized UCP")
    parser.add_argument("--columns", type=int, default=9, help="number of inner checkerboard corners across (default: 9)")
    parser.add_argument("--rows", type=int, default=6, help="number of inner checkerboard corners down (default: 6)")
    parser.add_argument("--square-size-mm", type=float, default=25.0, help="physical checkerboard square size in millimetres")
    parser.add_argument("--camera-id", default="0", help="Camera2 camera ID recorded by UrbanCapture")
    parser.add_argument("--minimum-views", type=int, default=10, help="minimum accepted views (default: 10)")
    parser.add_argument("--max-images", type=int, default=200)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = calibrate_checkerboard(
            args.image_dir,
            columns=args.columns,
            rows=args.rows,
            square_size_mm=args.square_size_mm,
            camera_id=args.camera_id,
            minimum_views=args.minimum_views,
            max_images=args.max_images,
        )
        output = args.output.expanduser().absolute()
        if output.exists():
            raise FileExistsError(f"Refusing to overwrite existing calibration: {output}")
        output.parent.mkdir(parents=True, exist_ok=True)
        rendered = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{output.name}.", suffix=".tmp", dir=output.parent
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(rendered)
                handle.flush()
                os.fsync(handle.fileno())
            # Recheck just before publication. This is intentionally a no-overwrite
            # workflow: a calibration is an immutable experiment result.
            if output.exists():
                raise FileExistsError(f"Refusing to overwrite existing calibration: {output}")
            os.replace(temporary_name, output)
        except Exception:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass
            raise
        print(f"Calibration written: {output}")
        print(f"Views: {report['calibration_image_count']} | RMS: {report['rms_reprojection_error_px']:.4f} px")
        for warning in report["warnings"]:
            print(f"WARNING: {warning}")
        return 0
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        print(f"error: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
