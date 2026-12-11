"""Offline diagnostics for Urban Capture Package (UCP) sessions.

The analyser reports measurable properties without pretending to infer motion,
image overlap, camera/IMU synchronization or metric accuracy that the package
does not contain. It supports UCP 0.1.0 and 0.2.0 and has no third-party
runtime dependencies.
"""
from __future__ import annotations

import csv
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

try:
    import numpy as np
    from PIL import Image
except ImportError:  # Image metrics are optional; structural UCP analysis remains stdlib-only.
    np = None
    Image = None

from .ucp import validate_session

ANALYSIS_SCHEMA_VERSION = "1.0.0"
SOF_MARKERS = {
    0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
}
MAX_JPEG_HEADER_BYTES = 16 * 1024 * 1024
MAX_IMAGE_PIXELS_FOR_QUALITY = 50_000_000
QUALITY_ANALYSIS_MAX_SIDE = 512


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    if not 0.0 <= percentile <= 100.0:
        raise ValueError("percentile must be in [0, 100]")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile / 100.0
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def _timestamp_summary(timestamps_ns: Iterable[int]) -> dict[str, Any]:
    timestamps = list(timestamps_ns)
    strictly_increasing = all(right > left for left, right in zip(timestamps, timestamps[1:]))
    result: dict[str, Any] = {
        "sample_count": len(timestamps),
        "start_ns": timestamps[0] if timestamps else None,
        "end_ns": timestamps[-1] if timestamps else None,
        "duration_seconds": None,
        "estimated_rate_hz": None,
        "strictly_increasing": strictly_increasing,
        "interval_ms": None,
    }
    if len(timestamps) < 2:
        return result
    intervals_ms = [
        (timestamps[index] - timestamps[index - 1]) / 1_000_000.0
        for index in range(1, len(timestamps))
    ]
    duration_ns = max(timestamps) - min(timestamps)
    result["duration_seconds"] = duration_ns / 1_000_000_000.0
    if strictly_increasing and duration_ns > 0:
        result["estimated_rate_hz"] = (len(timestamps) - 1) * 1_000_000_000.0 / duration_ns
    median_ms = statistics.median(intervals_ms)
    result["interval_ms"] = {
        "min": min(intervals_ms),
        "median": median_ms,
        "p95": _percentile(intervals_ms, 95.0),
        "max": max(intervals_ms),
        # This is an interval anomaly heuristic, not a sensor-drop counter.
        "count_over_3x_median": sum(value > median_ms * 3.0 for value in intervals_ms if value > 0.0),
        "non_positive_interval_count": sum(value <= 0.0 for value in intervals_ms),
    }
    return result


def _read_jpeg_dimensions(path: Path) -> tuple[int, int] | None:
    """Read JPEG SOF dimensions from headers without decoding the image.

    This is a structural check only. It does not validate entropy-coded image
    data, colour profiles, sharpness or photogrammetric quality.
    """
    consumed = 0
    try:
        with path.open("rb") as handle:
            if handle.read(2) != b"\xff\xd8":
                return None
            consumed = 2
            while consumed < MAX_JPEG_HEADER_BYTES:
                prefix = handle.read(1)
                if not prefix:
                    return None
                consumed += 1
                if prefix != b"\xff":
                    # Header markers must be preceded by an FF marker prefix.
                    return None
                marker_byte = handle.read(1)
                if not marker_byte:
                    return None
                consumed += 1
                while marker_byte == b"\xff":
                    marker_byte = handle.read(1)
                    if not marker_byte:
                        return None
                    consumed += 1
                marker = marker_byte[0]
                # Standalone markers have no length field.
                if marker in {0x01, *range(0xD0, 0xD8), 0xD8}:
                    continue
                if marker == 0xD9 or marker == 0xDA:
                    return None
                length_bytes = handle.read(2)
                if len(length_bytes) != 2:
                    return None
                consumed += 2
                segment_length = int.from_bytes(length_bytes, "big")
                if segment_length < 2:
                    return None
                if marker in SOF_MARKERS:
                    # SOF payload begins: sample precision, height, width.
                    sof = handle.read(5)
                    if len(sof) != 5:
                        return None
                    height = int.from_bytes(sof[1:3], "big")
                    width = int.from_bytes(sof[3:5], "big")
                    if width <= 0 or height <= 0:
                        return None
                    return width, height
                handle.seek(segment_length - 2, 1)
                consumed += segment_length - 2
    except OSError:
        return None
    return None



def _image_pixel_metrics(path: Path) -> dict[str, Any]:
    """Compute lightweight image-quality metrics when Pillow/NumPy are installed.

    Metrics are calculated on a grayscale thumbnail, not full-resolution pixels.
    They are comparative diagnostics, not calibrated blur/exposure measurements.
    """
    if Image is None or np is None:
        return {"status": "unavailable_dependency", "reason": "Install requirements-image.txt (Pillow and NumPy)."}
    try:
        with Image.open(path) as source:
            width, height = source.size
            if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS_FOR_QUALITY:
                return {
                    "status": "skipped_dimensions", "width": width, "height": height,
                    "reason": f"Image exceeds the {MAX_IMAGE_PIXELS_FOR_QUALITY}-pixel safety limit or has invalid dimensions.",
                }
            gray = source.convert("L")
            gray.thumbnail((QUALITY_ANALYSIS_MAX_SIDE, QUALITY_ANALYSIS_MAX_SIDE), Image.Resampling.LANCZOS)
            pixels = np.asarray(gray, dtype=np.uint8)
    except Exception as exc:  # Pillow can raise decoder-specific exceptions.
        return {"status": "decode_error", "reason": f"{type(exc).__name__}: {exc}"}

    if pixels.ndim != 2 or pixels.size < 9:
        return {"status": "decode_error", "reason": "Decoded image is too small for quality metrics."}
    values = pixels.astype(np.float32, copy=False)
    interior = values[1:-1, 1:-1]
    laplacian = (4.0 * interior - values[:-2, 1:-1] - values[2:, 1:-1]
                 - values[1:-1, :-2] - values[1:-1, 2:])
    reduced_hash = np.asarray(gray.resize((9, 8), Image.Resampling.LANCZOS), dtype=np.uint8)
    hash_bits = (reduced_hash[:, 1:] >= reduced_hash[:, :-1]).reshape(-1)
    perceptual_hash = 0
    for bit in hash_bits:
        perceptual_hash = (perceptual_hash << 1) | int(bit)
    return {
        "status": "available",
        "decoded_width": width,
        "decoded_height": height,
        "analysis_width": int(pixels.shape[1]),
        "analysis_height": int(pixels.shape[0]),
        "laplacian_variance": float(np.var(laplacian)),
        "luminance_mean": float(np.mean(values)),
        "luminance_p05": float(np.percentile(values, 5)),
        "luminance_p50": float(np.percentile(values, 50)),
        "luminance_p95": float(np.percentile(values, 95)),
        "dark_pixel_fraction_below_8": float(np.mean(pixels < 8)),
        "bright_pixel_fraction_above_247": float(np.mean(pixels > 247)),
        "difference_hash_64": f"{perceptual_hash:016x}",
    }


def _summarize_image_quality(frame_metrics: list[dict[str, Any]]) -> dict[str, Any]:
    available = [item for item in frame_metrics if item.get("status") == "available"]
    sharpness = [float(item["laplacian_variance"]) for item in available]
    brightness = [float(item["luminance_mean"]) for item in available]
    if not available:
        if frame_metrics and all(item.get("status") == "disabled_by_option" for item in frame_metrics):
            status = "disabled_by_option"
        else:
            status = "unavailable_dependency" if Image is None or np is None else "no_decodable_images"
        return {"status": status, "decoded_count": 0, "metrics": {}, "relative_low_sharpness_paths": [],
                "exact_duplicate_groups": [], "adjacent_near_duplicate_candidates": []}

    sorted_sharpness = sorted(sharpness)
    relative_low_paths: list[str] = []
    if len(available) >= 5:
        limit = max(1, math.ceil(len(available) * 0.10))
        relative_low_paths = [item["relative_path"] for item in sorted(available, key=lambda x: x["laplacian_variance"])[:limit]]

    exact_groups: dict[str, list[str]] = defaultdict(list)
    for item in available:
        if item.get("sha256"):
            exact_groups[str(item["sha256"])].append(str(item["relative_path"]))
    exact_duplicates = [paths for paths in exact_groups.values() if len(paths) > 1]

    near_duplicates: list[dict[str, Any]] = []
    for previous, current in zip(available, available[1:]):
        if not previous.get("difference_hash_64") or not current.get("difference_hash_64"):
            continue
        distance = (int(previous["difference_hash_64"], 16) ^ int(current["difference_hash_64"], 16)).bit_count()
        if distance <= 4 and previous.get("sha256") != current.get("sha256"):
            near_duplicates.append({
                "path_a": previous["relative_path"], "path_b": current["relative_path"],
                "difference_hash_hamming_distance": distance,
            })

    # Broad warning bands are intentionally conservative and scene-dependent.
    dark_candidates = sum(item["luminance_mean"] < 25.0 or item["dark_pixel_fraction_below_8"] > 0.50 for item in available)
    bright_candidates = sum(item["luminance_p95"] > 250.0 and item["bright_pixel_fraction_above_247"] > 0.20 for item in available)
    return {
        "status": "available",
        "decoded_count": len(available),
        "decode_error_count": len(frame_metrics) - len(available),
        "metrics": {
            "laplacian_variance_median": statistics.median(sharpness),
            "laplacian_variance_p10": _percentile(sharpness, 10.0),
            "laplacian_variance_p90": _percentile(sharpness, 90.0),
            "luminance_mean_median": statistics.median(brightness),
        },
        "relative_low_sharpness_paths": relative_low_paths,
        "dark_exposure_review_count": dark_candidates,
        "bright_exposure_review_count": bright_candidates,
        "exact_duplicate_groups": exact_duplicates,
        "adjacent_near_duplicate_candidates": near_duplicates,
        "thresholds_are_heuristics": True,
    }

def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def _read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [row for row in reader if row and any(v not in (None, "") for v in row.values())]


def _safe_package_file(root: Path, relative_path: str) -> Path:
    candidate = root.joinpath(*Path(relative_path).parts)
    resolved_root = root.resolve(strict=True)
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(f"Package file escapes session root: {relative_path}") from exc
    if candidate.is_symlink() or not resolved.is_file():
        raise ValueError(f"Package entry is not a regular file: {relative_path}")
    return resolved


def analyze_session(session_root: Path, *, image_pixel_analysis: bool = True) -> dict[str, Any]:
    """Validate and produce a diagnostics report for one UCP directory.

    Incomplete/recovered packages are analysed as useful diagnostic datasets,
    but remain explicitly labelled as incomplete. Invalid packages receive a
    validation-only report and are not trusted for deeper analysis.
    """
    root = session_root.expanduser().absolute()
    validation = validate_session(root)
    report: dict[str, Any] = {
        "analysis_schema_version": ANALYSIS_SCHEMA_VERSION,
        "session_root": str(root),
        "analysis_performed": False,
        "validation": validation.to_dict(),
        "session": {},
        "frames": {},
        "imu": {"streams": [], "summary": {}},
        "gnss": {},
        "time_alignment": {},
        "processing_gates": {},
        "recommendations": [],
    }
    recommendations: list[dict[str, str]] = report["recommendations"]
    for issue in validation.warnings:
        recommendations.append({
            "severity": "warning", "code": issue.code,
            "message": issue.message + (f" ({issue.path})" if issue.path else ""),
        })
    if not validation.valid:
        for issue in validation.errors:
            recommendations.append({
                "severity": "blocker", "code": issue.code,
                "message": issue.message + (f" ({issue.path})" if issue.path else ""),
            })
        report["processing_gates"] = {
            "package_integrity": "failed",
            "offline_reprocessing": "blocked_until_package_errors_are_fixed",
        }
        report["time_alignment"] = {
            "status": "not_evaluated", "reason": "UCP validation failed",
        }
        return report

    root = root.resolve(strict=True)
    manifest = _load_json(root / "manifest.json")
    version = manifest.get("ucp_version", "unknown")
    session = manifest.get("session", {})
    streams = manifest.get("streams", {})
    report["analysis_performed"] = True
    report["session"] = {
        "session_id": session.get("session_id"),
        "status": session.get("status"),
        "ucp_version": version,
        "created_utc": session.get("created_utc"),
        "closed_utc": session.get("closed_utc"),
        "device": manifest.get("device", {}),
        "declared_duration_seconds": (
            (session["end_monotonic_ns"] - session["start_monotonic_ns"]) / 1e9
            if isinstance(session.get("end_monotonic_ns"), int)
            and isinstance(session.get("start_monotonic_ns"), int)
            and session["end_monotonic_ns"] > session["start_monotonic_ns"] else None
        ),
    }
    if session.get("status") != "closed":
        recommendations.append({
            "severity": "warning", "code": "session_not_closed",
            "message": "This session is not finalized. It is useful for diagnostics but should not enter the production reconstruction pipeline yet.",
        })

    # Camera frames and callback-arrival timing.
    frame_index_path = _safe_package_file(root, "metadata/frame_index.json")
    frame_index = _load_json(frame_index_path)
    frames = frame_index.get("frames", [])
    frame_time_field = "camera_timestamp_ns" if version == "0.2.0" else "timestamp_monotonic_ns"
    camera_times = [int(frame[frame_time_field]) for frame in frames]
    frame_clock_domains = sorted({str(frame.get("clock_domain", "unknown")) for frame in frames})
    camera_sources = sorted({str(frame.get("camera_timestamp_source", "legacy_unknown")) for frame in frames})
    callback_times = [
        int(frame["image_callback_elapsed_realtime_ns"])
        for frame in frames if isinstance(frame.get("image_callback_elapsed_realtime_ns"), int)
    ]
    dimension_counts = Counter(f"{frame.get('width')}x{frame.get('height')}" for frame in frames)
    tracking_frames = [frame for frame in frames if frame.get("kind") == "tracking"]
    keyframe_frames = [frame for frame in frames if frame.get("kind") in {"keyframe", "tracking_and_keyframe"}]
    tracking_timestamps = [int(frame[frame_time_field]) for frame in tracking_frames]
    keyframe_timestamps = [int(frame[frame_time_field]) for frame in keyframe_frames]
    jpeg_count = 0
    jpeg_mismatches: list[dict[str, Any]] = []
    jpeg_unreadable: list[str] = []
    frame_bytes_total = 0
    image_metrics: list[dict[str, Any]] = []
    # High-rate tracking streams can contain thousands of nearly adjacent frames.
    # Header-check every frame, but decode at most 100 tracking images for quality
    # heuristics. Manual keyframes are always included in pixel analysis.
    tracking_stride = max(1, math.ceil(len(tracking_frames) / 100))
    tracking_sample_paths = {
        frame.get("relative_path") for index, frame in enumerate(tracking_frames)
        if index % tracking_stride == 0
    }
    tracking_pixels_skipped = 0
    for frame in frames:
        relative = frame.get("relative_path")
        image_path = _safe_package_file(root, relative)
        frame_bytes_total += image_path.stat().st_size
        if image_path.suffix.lower() not in {".jpg", ".jpeg"}:
            continue
        actual = _read_jpeg_dimensions(image_path)
        if actual is None:
            jpeg_unreadable.append(relative)
            continue
        jpeg_count += 1
        expected = (int(frame["width"]), int(frame["height"]))
        if actual != expected:
            jpeg_mismatches.append({
                "path": relative,
                "indexed_width": expected[0], "indexed_height": expected[1],
                "jpeg_width": actual[0], "jpeg_height": actual[1],
            })
        if not image_pixel_analysis:
            metrics = {"status": "disabled_by_option", "reason": "Pixel decoding disabled by the caller."}
        elif frame.get("kind") == "tracking" and relative not in tracking_sample_paths:
            tracking_pixels_skipped += 1
            metrics = {"status": "not_sampled", "reason": "Tracking pixel analysis is deterministically sampled; JPEG headers are still checked."}
        else:
            metrics = _image_pixel_metrics(image_path)
        metrics.update({
            "frame_id": frame.get("frame_id"),
            "relative_path": relative,
            "sha256": frame.get("sha256"),
        })
        image_metrics.append(metrics)
    source_unknown = any(item == "unknown" for item in camera_sources)
    source_realtime = bool(frames) and all(item == "realtime" for item in camera_sources)
    if not frames:
        recommendations.append({
            "severity": "blocker", "code": "no_camera_frames",
            "message": "No indexed images are present; the session cannot be used for photogrammetry.",
        })
    if len(frames) < 8:
        recommendations.append({
            "severity": "info", "code": "small_image_set",
            "message": f"Only {len(frames)} images are present. This can be useful for smoke tests, but usually does not provide enough coverage for a street segment.",
        })
    callback_series = _timestamp_summary(callback_times)
    if callback_times and not callback_series.get("strictly_increasing", True):
        recommendations.append({
            "severity": "warning", "code": "image_callback_time_non_monotonic",
            "message": "ImageReader callback-arrival timestamps are not strictly increasing in frame-index order. This does not change exposure timestamps, but should be investigated as a capture-ordering issue.",
        })
    if any(not frame.get("capture_result_available", True) for frame in frames):
        missing_results = sum(not frame.get("capture_result_available", True) for frame in frames)
        recommendations.append({
            "severity": "warning", "code": "capture_result_missing",
            "message": f"{missing_results} frame(s) have no paired TotalCaptureResult metadata; review exposure/ISO/focus metadata availability.",
        })
    if jpeg_unreadable:
        recommendations.append({
            "severity": "warning", "code": "jpeg_header_unreadable",
            "message": f"Could not parse a JPEG SOF header in {len(jpeg_unreadable)} indexed .jpg/.jpeg file(s). No image decode was attempted.",
        })
    if jpeg_mismatches:
        recommendations.append({
            "severity": "warning", "code": "jpeg_dimension_mismatch",
            "message": f"JPEG header dimensions disagree with frame metadata for {len(jpeg_mismatches)} image(s).",
        })
    image_quality = _summarize_image_quality(image_metrics)
    if image_quality["status"] == "disabled_by_option":
        recommendations.append({
            "severity": "info", "code": "image_quality_analysis_skipped",
            "message": "Pixel-level image diagnostics were disabled by the caller; JPEG header and UCP checks still ran.",
        })
    elif image_quality["status"] == "unavailable_dependency":
        recommendations.append({
            "severity": "info", "code": "image_quality_metrics_unavailable",
            "message": "Pixel-level sharpness/exposure diagnostics were skipped. Install requirements-image.txt to enable optional Pillow-based analysis.",
        })
    elif image_quality["status"] == "available":
        if image_quality["relative_low_sharpness_paths"]:
            recommendations.append({
                "severity": "info", "code": "relative_low_sharpness_candidates",
                "message": "Some images fall in the lowest 10% of session sharpness (relative heuristic); inspect them visually before excluding them.",
            })
        if image_quality["exact_duplicate_groups"] or image_quality["adjacent_near_duplicate_candidates"]:
            recommendations.append({
                "severity": "warning", "code": "duplicate_image_candidates",
                "message": "Exact or adjacent perceptual-hash duplicate candidates were found. They are not removed automatically and require visual review.",
            })
        if image_quality["dark_exposure_review_count"] or image_quality["bright_exposure_review_count"]:
            recommendations.append({
                "severity": "info", "code": "exposure_review_candidates",
                "message": "Some images fall into broad dark/bright luminance review bands. Scene content and intentional exposure may explain these values.",
            })
    if dimension_counts and len(dimension_counts) > 1:
        recommendations.append({
            "severity": "warning", "code": "mixed_frame_dimensions",
            "message": "The session contains multiple indexed image resolutions; inspect whether Camera2 changed output mode during capture.",
        })
    tracking_status: dict[str, Any] = {"status": "not_declared"}
    tracking_status_path = root / "tracking" / "tracking_status.json"
    if tracking_status_path.is_file():
        try:
            tracking_status = _load_json(tracking_status_path)
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            tracking_status = {"status": "unreadable", "error": f"{type(exc).__name__}: {exc}"}
            recommendations.append({
                "severity": "warning", "code": "tracking_status_unreadable",
                "message": "tracking/tracking_status.json exists but could not be parsed.",
            })
    tracking_rate = _timestamp_summary(tracking_timestamps)
    if tracking_frames and not tracking_rate.get("strictly_increasing", True):
        recommendations.append({
            "severity": "warning", "code": "tracking_timestamps_non_monotonic",
            "message": "Tracking-frame exposure timestamps are not strictly increasing.",
        })
    if tracking_status.get("configured") is True and not tracking_frames:
        recommendations.append({
            "severity": "warning", "code": "tracking_configured_without_frames",
            "message": "Camera2 tracking output was configured but no tracking JPEGs were committed.",
        })
    tracking_dropped = tracking_status.get("dropped_frame_count")
    tracking_recorded = len(tracking_frames)
    tracking_drop_fraction = (
        float(tracking_dropped) / (tracking_recorded + float(tracking_dropped))
        if isinstance(tracking_dropped, (int, float)) and tracking_dropped >= 0 and tracking_recorded + tracking_dropped > 0
        else None
    )
    if tracking_drop_fraction is not None and tracking_drop_fraction > 0.1:
        recommendations.append({
            "severity": "warning", "code": "tracking_drop_fraction_high",
            "message": f"The provisional tracking stream reports {tracking_drop_fraction:.1%} dropped frames; inspect storage and camera callback back-pressure.",
        })
    report["frames"] = {
        "count": len(frames),
        "kind_counts": dict(Counter(str(frame.get("kind", "unknown")) for frame in frames)),
        "indexed_dimensions": dict(dimension_counts),
        "file_bytes_total": frame_bytes_total,
        "mean_file_bytes": frame_bytes_total / len(frames) if frames else None,
        "camera_clock_domains": frame_clock_domains,
        "camera_timestamp_sources": camera_sources,
        "camera_timestamp_series": _timestamp_summary(camera_times),
        "tracking_stream": {
            "status": tracking_status.get("status"),
            "configured": tracking_status.get("configured"),
            "requested_fps": tracking_status.get("requested_fps"),
            "dimensions": {"width": tracking_status.get("width"), "height": tracking_status.get("height")},
            "frame_count_indexed": tracking_recorded,
            "recorded_frame_count_reported": tracking_status.get("recorded_frame_count"),
            "dropped_frame_count_reported": tracking_dropped,
            "throttled_frame_count_reported": tracking_status.get("throttled_frame_count"),
            "estimated_rate_hz_from_timestamps": tracking_rate.get("estimated_rate_hz"),
            "timestamp_series": tracking_rate,
            "drop_fraction_reported": tracking_drop_fraction,
            "pixel_quality_tracking_sample_stride": tracking_stride,
            "pixel_quality_tracking_frames_skipped": tracking_pixels_skipped,
        },
        "keyframe_stream": {
            "frame_count": len(keyframe_frames),
            "timestamp_series": _timestamp_summary(keyframe_timestamps),
        },
        "image_callback_elapsed_realtime_series": callback_series,
        "capture_result_missing_count": sum(not frame.get("capture_result_available", True) for frame in frames),
        "jpeg_header_inspection": {
            "inspected_count": len(jpeg_unreadable) + jpeg_count,
            "valid_header_count": jpeg_count,
            "unreadable_paths": jpeg_unreadable,
            "dimension_mismatches": jpeg_mismatches,
        },
        "image_quality": {
            **_summarize_image_quality(image_metrics),
            "per_frame": image_metrics,
        },
    }

    # IMU: keep each Android physical/logical sensor stream distinct. Legacy
    # UCP 0.1 CSVs are handled best-effort because their column layout was not
    # standardized by the original workstation-only writer.
    imu_streams: list[dict[str, Any]] = []
    imu_timestamps: list[int] = []
    imu_types: set[str] = set()
    imu_clock_domains: set[str] = set()
    imu_path = streams.get("imu", {}).get("path") if isinstance(streams.get("imu"), dict) else None
    imu_invalid_rows = 0
    if imu_path:
        columns, rows = _read_csv_rows(_safe_package_file(root, imu_path))
        grouped: dict[tuple[str, str], list[int]] = defaultdict(list)
        timestamp_field = next((name for name in ("timestamp_ns", "timestamp_monotonic_ns") if name in columns), None)
        if timestamp_field is None:
            recommendations.append({
                "severity": "warning", "code": "imu_csv_schema_unsupported",
                "message": "The IMU CSV does not contain a recognized timestamp column; raw rows were retained but cadence cannot be measured.",
            })
        else:
            for row in rows:
                try:
                    timestamp = int(row[timestamp_field])
                except (TypeError, ValueError):
                    imu_invalid_rows += 1
                    continue
                sensor_type = row.get("sensor_type") or row.get("sensor") or "legacy_unknown"
                sensor_id = row.get("sensor_id") or row.get("sensor_name") or "legacy_unknown"
                grouped[(sensor_type, sensor_id)].append(timestamp)
                imu_timestamps.append(timestamp)
                imu_types.add(sensor_type)
                if row.get("clock_domain"):
                    imu_clock_domains.add(row["clock_domain"])
            for (sensor_type, sensor_id), timestamps in sorted(grouped.items()):
                summary = _timestamp_summary(timestamps)
                summary.update({"sensor_type": sensor_type, "sensor_id": sensor_id})
                imu_streams.append(summary)
        by_type = Counter({sensor_type: sum(len(v) for (kind, _), v in grouped.items() if kind == sensor_type)
                           for sensor_type in imu_types})
    else:
        columns, rows, by_type = [], [], Counter()
    required_accel = bool({"accelerometer", "accelerometer_uncalibrated"} & imu_types)
    required_gyro = bool({"gyroscope", "gyroscope_uncalibrated"} & imu_types)
    # Android registration metadata separates the requested sensor interval
    # from the actual event cadence measured on the device. It is not inferred
    # from Sensor.minDelay because the framework treats that value as a hint.
    registration: dict[str, Any] = {}
    sensor_status_path = root / "sensors" / "sensor_status.json"
    if sensor_status_path.is_file():
        try:
            status_payload = _load_json(sensor_status_path)
            status_sensors = status_payload.get("sensors", {})
            if isinstance(status_sensors, dict):
                for sensor_name in (
                    "accelerometer", "accelerometer_uncalibrated",
                    "gyroscope", "gyroscope_uncalibrated",
                ):
                    raw = status_sensors.get(sensor_name)
                    if not isinstance(raw, dict):
                        continue
                    requested_period = raw.get("requested_sampling_period_us")
                    requested_rate = (
                        1_000_000.0 / float(requested_period)
                        if isinstance(requested_period, (int, float)) and requested_period > 0 else None
                    )
                    measured_rate = raw.get("measured_rate_hz")
                    if not isinstance(measured_rate, (int, float)) or not math.isfinite(float(measured_rate)):
                        measured_rate = None
                    registration[sensor_name] = {
                        "available": raw.get("available"),
                        "reason": raw.get("reason"),
                        "sensor_name": raw.get("name"),
                        "vendor": raw.get("vendor"),
                        "hardware_min_delay_us": raw.get("min_delay_us"),
                        "requested_sampling_period_us": requested_period,
                        "requested_rate_hz_from_period": requested_rate,
                        "measured_rate_hz_reported_by_device": measured_rate,
                        "sample_count_reported_by_device": raw.get("sample_count"),
                        "mean_interval_ns_reported_by_device": raw.get("mean_interval_ns"),
                        "large_gap_count_reported_by_device": raw.get("large_gap_count"),
                        "out_of_order_count_reported_by_device": raw.get("out_of_order_count"),
                        "timestamp_source": raw.get("timestamp_source"),
                    }
                    if requested_rate and measured_rate is not None and measured_rate < 0.8 * requested_rate:
                        recommendations.append({
                            "severity": "warning", "code": f"{sensor_name}_rate_below_requested_heuristic",
                            "message": (
                                f"The device reports {measured_rate:.1f} Hz for {sensor_name}, "
                                f"below 80% of the {requested_rate:.1f} Hz requested rate. "
                                "This is a diagnostic heuristic; inspect cadence, throttling and screen/power state."
                            ),
                        })
                    if raw.get("out_of_order_count", 0) not in (None, 0):
                        recommendations.append({
                            "severity": "warning", "code": f"{sensor_name}_out_of_order_samples",
                            "message": f"Android reported {raw.get('out_of_order_count')} out-of-order {sensor_name} timestamp(s).",
                        })
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            recommendations.append({
                "severity": "warning", "code": "sensor_status_unreadable",
                "message": f"Could not parse sensors/sensor_status.json: {type(exc).__name__}: {exc}",
            })
    report["imu"] = {
        "record_count": len(rows),
        "invalid_timestamp_rows": imu_invalid_rows,
        "column_names": columns,
        "sample_counts_by_type": dict(by_type),
        "clock_domains": sorted(imu_clock_domains),
        "streams": imu_streams,
        "device_registration": registration,
        "combined_elapsed_realtime_span": {
            "start_ns": min(imu_timestamps) if imu_timestamps else None,
            "end_ns": max(imu_timestamps) if imu_timestamps else None,
            "duration_seconds": (max(imu_timestamps) - min(imu_timestamps)) / 1e9 if len(imu_timestamps) > 1 else None,
            "record_count_across_sensor_streams": len(imu_timestamps),
        },
        "accelerometer_present": required_accel,
        "gyroscope_present": required_gyro,
    }
    if imu_invalid_rows:
        recommendations.append({
            "severity": "warning", "code": "imu_invalid_timestamp_rows",
            "message": f"Skipped {imu_invalid_rows} IMU row(s) whose timestamp could not be parsed.",
        })
    if not required_accel or not required_gyro:
        missing = [name for name, present in (("accelerometer", required_accel), ("gyroscope", required_gyro)) if not present]
        recommendations.append({
            "severity": "warning", "code": "imu_channel_missing",
            "message": f"Missing inertial channel(s): {', '.join(missing)}. Visual-inertial estimation must not proceed as if the full IMU were present.",
        })
    low_rate_streams = [stream for stream in imu_streams if stream.get("estimated_rate_hz") is not None and stream["estimated_rate_hz"] < 50.0]
    if low_rate_streams:
        recommendations.append({
            "severity": "warning", "code": "low_imu_rate_heuristic",
            "message": f"{len(low_rate_streams)} IMU stream(s) average below 50 Hz. This is a review threshold, not a universal VIO specification; inspect timestamps and motion requirements.",
        })

    # GNSS: report reported accuracy; never upgrade it to survey control.
    gnss_summary: dict[str, Any] = {"record_count": 0, "available": False}
    gnss_path = streams.get("gnss", {}).get("path") if isinstance(streams.get("gnss"), dict) else None
    gnss_times: list[int] = []
    gnss_invalid_rows = 0
    gnss_clock_domains: set[str] = set()
    gnss_accuracy: list[float] = []
    gnss_vertical_accuracy: list[float] = []
    gnss_mock_count = 0
    altitude_references: Counter[str] = Counter()
    latitudes: list[float] = []
    longitudes: list[float] = []
    if gnss_path:
        columns, rows = _read_csv_rows(_safe_package_file(root, gnss_path))
        timestamp_field = next((name for name in ("elapsed_realtime_ns", "timestamp_ns", "timestamp_monotonic_ns") if name in columns), None)
        if timestamp_field is None:
            recommendations.append({
                "severity": "warning", "code": "gnss_csv_schema_unsupported",
                "message": "The GNSS CSV does not contain a recognized timestamp column; fix-quality and timing statistics cannot be calculated.",
            })
        else:
            for row in rows:
                try:
                    gnss_times.append(int(row[timestamp_field]))
                except (TypeError, ValueError):
                    gnss_invalid_rows += 1
                    continue
                if row.get("clock_domain"):
                    gnss_clock_domains.add(row["clock_domain"])
                accuracy_value = row.get("horizontal_accuracy_m") or row.get("accuracy_m")
                if accuracy_value:
                    try:
                        value = float(accuracy_value)
                        if math.isfinite(value) and value >= 0.0:
                            gnss_accuracy.append(value)
                    except ValueError:
                        gnss_invalid_rows += 1
                vertical_value = row.get("vertical_accuracy_m")
                if vertical_value:
                    try:
                        value = float(vertical_value)
                        if math.isfinite(value) and value >= 0.0:
                            gnss_vertical_accuracy.append(value)
                    except ValueError:
                        gnss_invalid_rows += 1
                gnss_mock_count += row.get("is_mock", "false").strip().lower() == "true"
                altitude_references[row.get("altitude_reference") or "unknown"] += 1
                latitude_value = row.get("latitude_deg") or row.get("latitude")
                longitude_value = row.get("longitude_deg") or row.get("longitude")
                if latitude_value and longitude_value:
                    try:
                        latitude = float(latitude_value)
                        longitude = float(longitude_value)
                        if math.isfinite(latitude) and math.isfinite(longitude):
                            latitudes.append(latitude)
                            longitudes.append(longitude)
                        else:
                            gnss_invalid_rows += 1
                    except ValueError:
                        gnss_invalid_rows += 1
        gnss_summary = {
            "available": bool(rows),
            "record_count": len(rows),
            "invalid_rows": gnss_invalid_rows,
            "column_names": columns,
            "clock_domains": sorted(gnss_clock_domains),
            "timestamp_series": _timestamp_summary(gnss_times),
            "horizontal_accuracy_m": {
                "count": len(gnss_accuracy), "median": statistics.median(gnss_accuracy) if gnss_accuracy else None,
                "p95": _percentile(gnss_accuracy, 95.0), "max": max(gnss_accuracy) if gnss_accuracy else None,
            },
            "vertical_accuracy_m": {
                "count": len(gnss_vertical_accuracy), "median": statistics.median(gnss_vertical_accuracy) if gnss_vertical_accuracy else None,
                "p95": _percentile(gnss_vertical_accuracy, 95.0), "max": max(gnss_vertical_accuracy) if gnss_vertical_accuracy else None,
            },
            "mock_fix_count": gnss_mock_count,
            "altitude_reference_counts": dict(altitude_references),
            "geographic_bounds_wgs84": {
                "latitude_min": min(latitudes), "latitude_max": max(latitudes),
                "longitude_min": min(longitudes), "longitude_max": max(longitudes),
            } if latitudes else None,
        }
        if gnss_mock_count:
            recommendations.append({
                "severity": "warning", "code": "mock_gnss_fixes",
                "message": f"{gnss_mock_count} GNSS fix(es) are marked as mock; do not use them as geographic observations.",
            })
        median_accuracy = gnss_summary["horizontal_accuracy_m"]["median"]
        if median_accuracy is not None and median_accuracy > 10.0:
            recommendations.append({
                "severity": "warning", "code": "coarse_gnss_accuracy",
                "message": f"Median reported horizontal GNSS accuracy is {median_accuracy:.1f} m. Treat GNSS as coarse initialization/aiding only, not as survey control.",
            })
    if gnss_invalid_rows:
        recommendations.append({
            "severity": "warning", "code": "gnss_invalid_rows",
            "message": f"GNSS diagnostics skipped {gnss_invalid_rows} row field(s) that could not be interpreted numerically.",
        })
    report["gnss"] = gnss_summary

    # Cross-stream time comparison is allowed only for explicitly shared domains.
    frame_start = min(camera_times) if camera_times else None
    frame_end = max(camera_times) if camera_times else None
    imu_start = min(imu_timestamps) if imu_timestamps else None
    imu_end = max(imu_timestamps) if imu_timestamps else None
    gnss_start = min(gnss_times) if gnss_times else None
    gnss_end = max(gnss_times) if gnss_times else None
    imu_clock_is_elapsed_realtime = bool(imu_timestamps) and (
        imu_clock_domains == {"android_sensor_event_elapsed_realtime_ns"}
        or (version == "0.1.0" and imu_clock_domains == {"android_elapsed_realtime_ns"})
    )
    gnss_clock_is_elapsed_realtime = bool(gnss_times) and (
        gnss_clock_domains == {"android_elapsed_realtime_ns"}
    )
    can_compare_camera_imu = False
    if version == "0.2.0":
        can_compare_camera_imu = bool(imu_timestamps) and imu_clock_is_elapsed_realtime and source_realtime and all(
            frame.get("elapsed_realtime_comparable") is True
            and frame.get("clock_domain") == "android_elapsed_realtime_ns"
            for frame in frames
        )
    else:
        can_compare_camera_imu = bool(frames and imu_timestamps) and imu_clock_is_elapsed_realtime and all(
            frame.get("clock_domain") in {
                "android_elapsed_realtime_ns",
                "android_sensor_event_elapsed_realtime_ns",
            }
            for frame in frames
        )
    alignment: dict[str, Any] = {
        "camera_source": camera_sources,
        "camera_imu_comparable_by_contract": can_compare_camera_imu,
        "camera_imu_overlap_seconds": None,
        "camera_imu_overlap_fraction_of_frame_span": None,
        "gnss_and_imu_share_elapsed_realtime_domain": gnss_clock_is_elapsed_realtime and imu_clock_is_elapsed_realtime,
    }
    if can_compare_camera_imu and frame_start is not None and imu_start is not None and frame_end is not None and imu_end is not None:
        overlap_ns = max(0, min(frame_end, imu_end) - max(frame_start, imu_start))
        frame_span_ns = max(0, frame_end - frame_start)
        alignment["camera_imu_overlap_seconds"] = overlap_ns / 1e9
        alignment["camera_imu_overlap_fraction_of_frame_span"] = (
            min(1.0, overlap_ns / frame_span_ns) if frame_span_ns > 0 else None
        )
        alignment["status"] = "comparable_by_clock_contract_not_calibrated"
        overlap_fraction = alignment["camera_imu_overlap_fraction_of_frame_span"]
        if overlap_fraction is not None and overlap_fraction < 0.95:
            recommendations.append({
                "severity": "warning", "code": "camera_imu_temporal_overlap_low",
                "message": f"Only {overlap_fraction:.1%} of the frame timestamp span overlaps the recorded IMU span. Check whether sensor recording started early enough and stopped late enough.",
            })
        recommendations.append({
            "severity": "info", "code": "camera_imu_clock_contract_realtime",
            "message": "Camera2 declares REALTIME and its timestamps share elapsedRealtime's time base. This establishes clock-domain comparability, not camera/IMU extrinsic calibration or a verified residual synchronization error.",
        })
    elif frames and source_unknown:
        alignment["status"] = "blocked_unknown_camera_clock"
        alignment["reason"] = "Camera2 SENSOR_INFO_TIMESTAMP_SOURCE is UNKNOWN; callback arrival time is not an exposure timestamp and cannot be substituted for it."
        recommendations.append({
            "severity": "blocker", "code": "camera_imu_time_alignment_blocked",
            "message": "Camera and IMU timestamps cannot be directly fused. Retain them as separate clock domains until a dedicated synchronization experiment establishes a mapping with uncertainty.",
        })
    elif frames:
        alignment["status"] = "not_established"
        alignment["reason"] = "The package does not declare a common camera/elapsed-realtime clock domain."
    else:
        alignment["status"] = "not_evaluated_no_frames"
    if gnss_clock_is_elapsed_realtime and imu_clock_is_elapsed_realtime:
        elapsed_overlap_ns = max(0, min(max(gnss_times), max(imu_timestamps)) - max(min(gnss_times), min(imu_timestamps)))
        alignment["gnss_imu_overlap_seconds"] = elapsed_overlap_ns / 1e9
    report["time_alignment"] = alignment

    calibration = manifest.get("calibration", {})
    has_intrinsics = bool(calibration.get("camera_intrinsics"))
    has_extrinsics = bool(calibration.get("camera_imu_extrinsics"))
    report["processing_gates"] = {
        "package_integrity": "passed",
        "image_sequence": "available" if len(frames) >= 2 and not jpeg_unreadable and not jpeg_mismatches else "needs_review",
        "imu_accelerometer": "available" if required_accel else "missing",
        "imu_gyroscope": "available" if required_gyro else "missing",
        "camera_imu_time_alignment": "comparable_by_clock_contract" if can_compare_camera_imu else "blocked_or_unestablished",
        "camera_intrinsics": "present" if has_intrinsics else "not_calibrated",
        "camera_imu_extrinsics": "present" if has_extrinsics else "not_calibrated",
        "gnss_aiding": "available" if gnss_times else "unavailable",
        "photogrammetry_overlap": "not_measurable_from_manual_frame_index",
        "metric_georeferencing": "not_established_by_package_analysis",
    }
    recommendations.append({
        "severity": "info", "code": "manual_capture_limitations",
        "message": "This report does not measure image overlap, baseline, parallax, blur, rolling shutter, camera intrinsics or camera-IMU extrinsics. These require additional image/geometry and calibration experiments.",
    })
    return report


def render_text_report(report: dict[str, Any]) -> str:
    """Render a compact, human-readable session diagnosis."""
    if not report.get("analysis_performed"):
        errors = report.get("validation", {}).get("errors", [])
        lines = ["UCP SESSION ANALYSIS: BLOCKED", f"Session: {report.get('session_root')}" ]
        lines.extend(f"- {item.get('code')}: {item.get('message')}" for item in errors)
        return "\n".join(lines)

    session = report["session"]
    frames = report["frames"]
    imu = report["imu"]
    gnss = report["gnss"]
    alignment = report["time_alignment"]
    lines = [
        "UCP SESSION ANALYSIS",
        f"Session: {session.get('session_id')} | status={session.get('status')} | UCP={session.get('ucp_version')}",
        f"Device: {session.get('device', {}).get('manufacturer')} {session.get('device', {}).get('model')}",
        f"Validation: PASS ({report['validation'].get('files_checked')} files, {report['validation'].get('frames_checked')} frames checked)",
        f"Frames: {frames['count']} | dimensions={frames['indexed_dimensions']} | image bytes={frames['file_bytes_total']}",
        f"JPEG headers: {frames['jpeg_header_inspection']['valid_header_count']} valid; "
        f"{len(frames['jpeg_header_inspection']['unreadable_paths'])} unreadable; "
        f"{len(frames['jpeg_header_inspection']['dimension_mismatches'])} dimension mismatch(es)",
        f"Image quality: {frames.get('image_quality', {}).get('status')} | "
        f"decoded={frames.get('image_quality', {}).get('decoded_count', 0)} | "
        f"median Laplacian variance={frames.get('image_quality', {}).get('metrics', {}).get('laplacian_variance_median')}",
        f"IMU: {imu['record_count']} samples | types={imu['sample_counts_by_type']}",
        f"IMU device registration: {imu.get('device_registration', {})}",
        f"GNSS: {gnss.get('record_count', 0)} fixes | horizontal accuracy median="
        f"{gnss.get('horizontal_accuracy_m', {}).get('median')}",
        f"Camera/IMU time alignment: {alignment.get('status')}",
        "Processing gates:",
    ]
    lines.extend(f"  {key}: {value}" for key, value in report.get("processing_gates", {}).items())
    lines.append("Recommendations:")
    if report.get("recommendations"):
        lines.extend(f"  [{item['severity'].upper()}] {item['code']}: {item['message']}" for item in report["recommendations"])
    else:
        lines.append("  None")
    return "\n".join(lines)
