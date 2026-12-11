"""Portable Urban Capture Package (UCP) creation, append and validation.

This module deliberately uses only the Python standard library. It validates
filesystem safety and project-level invariants; JSON Schema validation remains
an additional CI check when the optional `jsonschema` package is installed.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

SUPPORTED_UCP_VERSION = "0.1.0"  # Version emitted by the workstation-side legacy session builder.
SUPPORTED_UCP_VERSIONS = {"0.1.0", "0.2.0"}
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
FRAME_KINDS = {"tracking", "keyframe", "tracking_and_keyframe"}


@dataclass
class ValidationIssue:
    severity: str
    code: str
    message: str
    path: str | None = None


@dataclass
class ValidationReport:
    session_root: str
    valid: bool = True
    files_checked: int = 0
    frames_checked: int = 0
    issues: list[ValidationIssue] = field(default_factory=list)

    def add(self, severity: str, code: str, message: str, path: str | None = None) -> None:
        self.issues.append(ValidationIssue(severity, code, message, path))
        if severity == "error":
            self.valid = False

    @property
    def errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "warning"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_root": self.session_root,
            "valid": self.valid,
            "files_checked": self.files_checked,
            "frames_checked": self.frames_checked,
            "errors": [asdict(item) for item in self.errors],
            "warnings": [asdict(item) for item in self.warnings],
        }


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _safe_relative_path(value: Any) -> PurePosixPath:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("relative path must be a non-empty string")
    if "\\" in value or "\x00" in value:
        raise ValueError("path must use POSIX separators and contain no NUL bytes")
    posix = PurePosixPath(value)
    windows = PureWindowsPath(value)
    if posix.is_absolute() or windows.is_absolute() or windows.drive:
        raise ValueError("absolute paths and drive-qualified paths are forbidden")
    raw_parts = value.split("/")
    if not posix.parts or any(part in ("", ".", "..") for part in raw_parts):
        raise ValueError("path traversal and ambiguous path components are forbidden")
    return posix


def _resolve_inside(root: Path, value: Any, *, must_exist: bool = True) -> Path:
    relative = _safe_relative_path(value)
    candidate = root
    for part in relative.parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise ValueError(f"symlinks are forbidden in UCP packages: {value}")
    if must_exist and not candidate.exists():
        raise FileNotFoundError(f"missing file: {value}")
    # Resolve symlinks before checking containment. A symlink pointing outside
    # the package must never be treated as package content.
    resolved_root = root.resolve(strict=True)
    resolved = candidate.resolve(strict=must_exist)
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(f"path resolves outside the UCP package: {value}") from exc
    return candidate


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_manifest(root: Path) -> dict[str, Any]:
    manifest_path = root / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("manifest.json must not be a symbolic link")
    if not manifest_path.is_file():
        raise FileNotFoundError("manifest.json is missing")
    manifest = _read_json(manifest_path)
    if not isinstance(manifest, dict):
        raise ValueError("manifest.json must contain a JSON object")
    return manifest


def create_session(
    session_root: Path,
    *,
    manufacturer: str = "Unknown",
    model: str = "Unknown",
    android_api: int = 1,
    app_version: str = "0.3.0-dev",
    notes: str = "Created by UrbanMapper CLI; no sensor data has been recorded yet.",
) -> dict[str, Any]:
    """Create a new, empty UCP session in the incomplete state."""
    root = session_root.expanduser().absolute()
    if root.exists():
        raise FileExistsError(f"refusing to overwrite existing path: {root}")
    if android_api < 1:
        raise ValueError("android_api must be >= 1; use 1 to indicate an unknown API level")

    directories = [
        "calibration", "frames/tracking", "frames/keyframes", "sensors",
        "tracking", "metadata", "references",
    ]
    for directory in directories:
        (root / directory).mkdir(parents=True, exist_ok=True)

    start_ns = __import__("time").monotonic_ns()
    manifest: dict[str, Any] = {
        "schema_version": SUPPORTED_UCP_VERSION,
        "ucp_version": SUPPORTED_UCP_VERSION,
        "session": {
            "session_id": str(uuid.uuid4()),
            "status": "incomplete",
            "created_utc": utc_now_iso(),
            "closed_utc": None,
            "start_monotonic_ns": start_ns,
            "end_monotonic_ns": None,
            "notes": notes,
        },
        "device": {
            "manufacturer": manufacturer,
            "model": model,
            "android_api": android_api,
            "app_version": app_version,
            "build_fingerprint": None,
            "device_profile_id": None,
        },
        "time_model": {
            "primary_clock_domain": "pending_first_frame_clock_domain",
            "utc_mapping_available": False,
            "mapping_method": None,
            "estimated_offset_ns": None,
            "estimated_drift_ppm": None,
            "uncertainty_ns": None,
        },
        "coordinate_reference": {
            "gnss_source_crs": "EPSG:4326",
            "project_horizontal_epsg": 25830,
            "height_reference": "unknown",
            "vertical_transform_applied": False,
            "vertical_transform_id": None,
        },
        "streams": {
            "frames": {"available": False, "path": None, "record_count": 0,
                        "unavailable_reason": "No camera frames recorded", "format": None},
            "imu": {"available": False, "path": None, "record_count": 0,
                     "unavailable_reason": "No IMU samples recorded", "format": None},
            "gnss": {"available": False, "path": None, "record_count": 0,
                      "unavailable_reason": "No GNSS fixes recorded", "format": None},
            "provisional_tracking": {"available": False, "path": None, "record_count": 0,
                                     "unavailable_reason": "Tracking has not been implemented", "format": None},
        },
        "calibration": {
            "camera_intrinsics": None,
            "camera_imu_extrinsics": None,
            "imu_calibration": None,
        },
        "reference_map": None,
        "integrity": {"algorithm": "SHA-256", "checksum_file": "checksums.sha256", "verified": None},
    }

    _atomic_write_json(root / "metadata/frame_index.json", {"schema_version": SUPPORTED_UCP_VERSION, "frames": []})
    _atomic_write_json(root / "sensors/sensor_status.json", {
        "schema_version": SUPPORTED_UCP_VERSION,
        "sensors": {
            "accelerometer": {"available": False, "reason": "not recorded"},
            "gyroscope": {"available": False, "reason": "not recorded"},
            "gnss": {"available": False, "reason": "not recorded"},
        },
    })
    _atomic_write_json(root / "manifest.json", manifest)
    (root / "checksums.sha256").write_text(
        "# SHA-256 manifest for all regular UCP files except this checksum file.\n",
        encoding="utf-8",
    )
    return manifest


def append_frame(
    session_root: Path,
    image_path: Path,
    *,
    timestamp_monotonic_ns: int,
    clock_domain: str,
    width: int,
    height: int,
    kind: str = "keyframe",
    camera_id: str | None = None,
    exposure_time_ns: int | None = None,
    iso: int | None = None,
    focus_distance_diopters: float | None = None,
) -> dict[str, Any]:
    """Copy one captured image into the UCP and append its frame-index record."""
    root = session_root.expanduser().resolve(strict=True)
    manifest = _load_manifest(root)
    if manifest.get("session", {}).get("status") == "closed":
        raise ValueError("cannot append to a closed UCP session")
    if kind not in FRAME_KINDS:
        raise ValueError(f"kind must be one of: {', '.join(sorted(FRAME_KINDS))}")
    if timestamp_monotonic_ns < 0 or width <= 0 or height <= 0:
        raise ValueError("timestamp must be non-negative and image dimensions must be positive")
    if not clock_domain.strip():
        raise ValueError("clock_domain must be explicitly supplied")
    source = image_path.expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError("image source must be a regular file")
    suffix = source.suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}:
        raise ValueError("unsupported image extension; use JPEG, PNG, WebP or TIFF")

    index_path = root / "metadata/frame_index.json"
    index = _read_json(index_path)
    frames = index.get("frames")
    if not isinstance(frames, list):
        raise ValueError("metadata/frame_index.json has no frames array")
    if frames and timestamp_monotonic_ns <= frames[-1]["timestamp_monotonic_ns"]:
        raise ValueError("frame timestamps must be strictly increasing in the declared clock domain")
    if frames and clock_domain != frames[-1].get("clock_domain"):
        raise ValueError("camera clock domain cannot change within a UCP frame stream")

    frame_number = len(frames) + 1
    frame_id = f"frame_{frame_number:06d}"
    folder = "frames/tracking" if kind == "tracking" else "frames/keyframes"
    relative_path = f"{folder}/{frame_id}{suffix}"
    destination = root / relative_path
    if destination.exists():
        raise FileExistsError(f"frame destination already exists: {relative_path}")

    temporary = destination.with_name(destination.name + ".tmp")
    try:
        shutil.copyfile(source, temporary)
        with temporary.open("r+b") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    record = {
        "frame_id": frame_id,
        "relative_path": relative_path,
        "timestamp_monotonic_ns": timestamp_monotonic_ns,
        "timestamp_utc": None,
        "clock_domain": clock_domain,
        "width": width,
        "height": height,
        "kind": kind,
        "camera_id": camera_id,
        "exposure_time_ns": exposure_time_ns,
        "iso": iso,
        "focus_distance_diopters": focus_distance_diopters,
        "sha256": sha256_file(destination),
    }
    frames.append(record)
    if len(frames) == 1:
        # The capture stream, not the workstation's package-creation clock,
        # defines the session's monotonic start domain.
        manifest["session"]["start_monotonic_ns"] = timestamp_monotonic_ns
        manifest["time_model"]["primary_clock_domain"] = clock_domain
    _atomic_write_json(index_path, index)

    stream = manifest["streams"]["frames"]
    stream.update({
        "available": True,
        "path": "metadata/frame_index.json",
        "record_count": len(frames),
        "unavailable_reason": None,
        "format": "json-frame-index-v0.1.0",
    })
    _atomic_write_json(root / "manifest.json", manifest)
    return record


def _write_checksums(root: Path, checksum_relative_path: str) -> int:
    checksum_path = _resolve_inside(root, checksum_relative_path, must_exist=False)
    entries: list[tuple[str, str]] = []
    for current_root, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(current_root)
        for dirname in list(dirnames):
            candidate = current / dirname
            if candidate.is_symlink():
                raise ValueError(f"symlink directory is forbidden in UCP: {candidate.relative_to(root)}")
        for filename in filenames:
            path = current / filename
            if path.is_symlink():
                raise ValueError(f"symlink file is forbidden in UCP: {path.relative_to(root)}")
            if path.resolve() == checksum_path.resolve(strict=False):
                continue
            relative = path.relative_to(root).as_posix()
            entries.append((relative, sha256_file(path)))
    entries.sort(key=lambda item: item[0])
    content = "".join(f"{digest}  {relative}\n" for relative, digest in entries)
    checksum_path.parent.mkdir(parents=True, exist_ok=True)
    checksum_path.write_text(content, encoding="utf-8", newline="\n")
    return len(entries)


def finalize_session(session_root: Path, *, end_monotonic_ns: int | None = None) -> ValidationReport:
    """Close a populated session and write SHA-256 checksums atomically enough for local use."""
    root = session_root.expanduser().resolve(strict=True)
    manifest = _load_manifest(root)
    if manifest.get("session", {}).get("status") == "closed":
        raise ValueError("session is already closed")
    frame_index = _read_json(root / "metadata/frame_index.json")
    if not frame_index.get("frames"):
        raise ValueError("refusing to close an empty capture; append at least one frame first")

    primary_clock = manifest.get("time_model", {}).get("primary_clock_domain")
    if end_monotonic_ns is None and primary_clock != "python_time.monotonic_ns":
        raise ValueError(
            "cannot invent an end timestamp from the workstation clock for a device-clock session; "
            "supply --end-timestamp-ns from the same clock domain or finalize on the capture device"
        )
    end_ns = end_monotonic_ns if end_monotonic_ns is not None else __import__("time").monotonic_ns()
    start_ns = manifest["session"]["start_monotonic_ns"]
    if end_ns <= start_ns:
        raise ValueError("end_monotonic_ns must be greater than the session start")
    manifest["session"].update({"status": "closed", "closed_utc": utc_now_iso(), "end_monotonic_ns": end_ns})
    manifest["integrity"]["verified"] = True

    def rollback_to_incomplete() -> None:
        manifest["session"].update({"status": "incomplete", "closed_utc": None, "end_monotonic_ns": None})
        manifest["integrity"]["verified"] = None
        _atomic_write_json(root / "manifest.json", manifest)
        _write_checksums(root, manifest["integrity"]["checksum_file"])

    try:
        _atomic_write_json(root / "manifest.json", manifest)
        _write_checksums(root, manifest["integrity"]["checksum_file"])
        report = validate_session(root)
        if not report.valid:
            rollback_to_incomplete()
        return report
    except Exception:
        rollback_to_incomplete()
        raise


def _parse_checksum_file(path: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if len(line) < 66 or not SHA256_RE.match(line[:64]) or line[64] not in {" ", "*"}:
            raise ValueError(f"invalid checksum entry at line {line_number}")
        relative = line[65:].strip()
        _safe_relative_path(relative)
        if relative in seen:
            raise ValueError(f"duplicate checksum path at line {line_number}: {relative}")
        seen.add(relative)
        entries.append((line[:64].lower(), relative))
    return entries


def validate_session(session_root: Path) -> ValidationReport:
    """Validate UCP structure, paths, frame ordering and all listed checksums."""
    root = session_root.expanduser().absolute()
    report = ValidationReport(session_root=str(root))
    if not root.exists() or not root.is_dir():
        report.add("error", "session_root_missing", "UCP session directory does not exist")
        return report
    try:
        root = root.resolve(strict=True)
        for current_root, dirnames, filenames in os.walk(root, followlinks=False):
            current = Path(current_root)
            for name in list(dirnames) + filenames:
                candidate = current / name
                if candidate.is_symlink():
                    report.add("error", "symlink_in_package", "symbolic links are forbidden in UCP packages",
                               candidate.relative_to(root).as_posix())
        manifest = _load_manifest(root)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        report.add("error", "manifest_unreadable", str(exc), "manifest.json")
        return report

    required = {"schema_version", "ucp_version", "session", "device", "time_model",
                "coordinate_reference", "streams", "integrity"}
    missing = sorted(required - manifest.keys())
    if missing:
        report.add("error", "manifest_missing_fields", f"Missing manifest fields: {', '.join(missing)}", "manifest.json")
    package_version = manifest.get("ucp_version")
    if package_version not in SUPPORTED_UCP_VERSIONS or manifest.get("schema_version") != package_version:
        report.add("error", "unsupported_ucp_version",
                   f"Supported UCP versions are {', '.join(sorted(SUPPORTED_UCP_VERSIONS))}", "manifest.json")

    session = manifest.get("session", {})
    if not isinstance(session, dict):
        report.add("error", "invalid_session_object", "session must be an object", "manifest.json")
        session = {}
    if session.get("status") not in {"recording", "incomplete", "closed"}:
        report.add("error", "invalid_session_status", "session.status must be recording, incomplete or closed", "manifest.json")
    if not isinstance(session.get("start_monotonic_ns"), int) or session.get("start_monotonic_ns", -1) < 0:
        report.add("error", "invalid_start_timestamp", "start_monotonic_ns must be a non-negative integer", "manifest.json")
    if session.get("status") == "closed":
        if not isinstance(session.get("end_monotonic_ns"), int) or session.get("end_monotonic_ns", -1) <= session.get("start_monotonic_ns", -1):
            report.add("error", "invalid_end_timestamp", "closed session must have end_monotonic_ns > start_monotonic_ns", "manifest.json")
        if not session.get("closed_utc"):
            report.add("error", "missing_closed_utc", "closed session must declare closed_utc", "manifest.json")

    streams = manifest.get("streams", {})
    if not isinstance(streams, dict):
        report.add("error", "invalid_streams_object", "streams must be an object", "manifest.json")
        streams = {}
    for name in ("frames", "imu", "gnss"):
        stream = streams.get(name)
        if not isinstance(stream, dict):
            report.add("error", "missing_stream", f"Required stream '{name}' is missing", "manifest.json")
            continue
        available = stream.get("available")
        count = stream.get("record_count")
        if not isinstance(available, bool) or not isinstance(count, int) or count < 0:
            report.add("error", "invalid_stream_metadata", f"Stream '{name}' has invalid available/record_count fields", "manifest.json")
            continue
        if available:
            if count <= 0:
                report.add("error", "empty_available_stream", f"Available stream '{name}' must have at least one record", "manifest.json")
            try:
                stream_path = _resolve_inside(root, stream.get("path"), must_exist=True)
                if not stream_path.is_file():
                    raise ValueError("stream path must reference a regular file")
            except (ValueError, FileNotFoundError, OSError) as exc:
                report.add("error", "stream_path_invalid", f"Stream '{name}': {exc}", "manifest.json")
        elif stream.get("path") is not None or not stream.get("unavailable_reason"):
            report.add("error", "stream_unavailability_ambiguous",
                       f"Unavailable stream '{name}' must have path=null and a reason", "manifest.json")

    frame_stream_value = streams.get("frames", {}) if isinstance(streams, dict) else {}
    frame_stream = frame_stream_value if isinstance(frame_stream_value, dict) else {}
    frame_index_path = root / "metadata/frame_index.json"
    frames: list[dict[str, Any]] = []
    frame_index_exists = frame_index_path.exists()
    if frame_index_exists:
        try:
            safe_frame_index_path = _resolve_inside(root, "metadata/frame_index.json", must_exist=True)
            if not safe_frame_index_path.is_file():
                raise ValueError("frame index path is not a regular file")
            index = _read_json(safe_frame_index_path)
            if not isinstance(index, dict) or index.get("schema_version") != package_version or not isinstance(index.get("frames"), list):
                raise ValueError(f"frame index schema_version must match UCP {package_version} and contain a frames array")
            frames = index["frames"]
            seen_ids: set[str] = set()
            seen_paths: set[str] = set()
            last_timestamp = -1
            first_clock_domain: str | None = None
            unknown_camera_clock_warned = False
            for position, frame in enumerate(frames):
                label = f"metadata/frame_index.json:frames[{position}]"
                if not isinstance(frame, dict):
                    report.add("error", "invalid_frame_record", "frame record must be an object", label)
                    continue
                frame_id = frame.get("frame_id")
                if not isinstance(frame_id, str) or not frame_id or frame_id in seen_ids:
                    report.add("error", "duplicate_or_invalid_frame_id", "frame_id must be non-empty and unique", label)
                else:
                    seen_ids.add(frame_id)

                if package_version == "0.1.0":
                    timestamp = frame.get("timestamp_monotonic_ns")
                    clock_domain = frame.get("clock_domain")
                    if not isinstance(timestamp, int) or timestamp < 0 or timestamp <= last_timestamp:
                        report.add("error", "non_monotonic_frame_time", "frame timestamps must be non-negative and strictly increasing", label)
                    elif isinstance(timestamp, int):
                        last_timestamp = timestamp
                    if not isinstance(clock_domain, str) or not clock_domain:
                        report.add("error", "missing_frame_clock_domain", "clock_domain must be non-empty", label)
                    elif first_clock_domain is None:
                        first_clock_domain = clock_domain
                    elif clock_domain != first_clock_domain:
                        report.add("error", "mixed_frame_clock_domains", "all frames in this stream must use one clock domain", label)
                else:
                    timestamp = frame.get("camera_timestamp_ns")
                    camera_id = frame.get("camera_id")
                    camera_source = frame.get("camera_timestamp_source")
                    clock_domain = frame.get("clock_domain")
                    comparable = frame.get("elapsed_realtime_comparable")
                    if not isinstance(timestamp, int) or timestamp <= 0 or timestamp <= last_timestamp:
                        report.add("error", "non_monotonic_frame_time", "camera timestamps must be positive and strictly increasing within one camera stream", label)
                    elif isinstance(timestamp, int):
                        last_timestamp = timestamp
                    if not isinstance(camera_source, str) or camera_source not in {"unknown", "realtime"}:
                        report.add("error", "invalid_camera_timestamp_source", "camera_timestamp_source must be unknown or realtime", label)
                    if not isinstance(clock_domain, str) or not clock_domain:
                        report.add("error", "missing_frame_clock_domain", "clock_domain must be non-empty", label)
                    if not isinstance(camera_id, str) or not camera_id:
                        report.add("error", "invalid_frame_camera_id", "camera_id must be a non-empty string", label)
                    if not isinstance(comparable, bool):
                        report.add("error", "missing_clock_comparability", "elapsed_realtime_comparable must be boolean", label)
                    elif camera_source == "realtime" and comparable is not True:
                        report.add("error", "camera_clock_semantics_mismatch", "REALTIME camera timestamps must declare elapsedRealtime comparability", label)
                    elif camera_source == "unknown" and comparable is not False:
                        report.add("error", "camera_clock_semantics_mismatch", "UNKNOWN camera timestamps must not claim elapsedRealtime comparability", label)
                    if camera_source == "realtime" and clock_domain != "android_elapsed_realtime_ns":
                        report.add("error", "camera_clock_domain_mismatch", "REALTIME camera clock domain must be android_elapsed_realtime_ns", label)
                    if camera_source == "unknown" and isinstance(clock_domain, str) and not clock_domain.startswith("camera2_unknown:"):
                        report.add("error", "camera_clock_domain_mismatch", "UNKNOWN camera clock domain must start with camera2_unknown:", label)
                    if first_clock_domain is None:
                        first_clock_domain = clock_domain if isinstance(clock_domain, str) else None
                    elif clock_domain != first_clock_domain:
                        report.add("error", "mixed_frame_clock_domains", "all frames in this stream must use one camera clock domain", label)
                    callback_elapsed = frame.get("image_callback_elapsed_realtime_ns")
                    if callback_elapsed is not None and (not isinstance(callback_elapsed, int) or callback_elapsed < 0):
                        report.add("error", "invalid_callback_timestamp", "image_callback_elapsed_realtime_ns must be null or a non-negative integer", label)
                    if not isinstance(frame.get("capture_result_available"), bool):
                        report.add("error", "invalid_capture_result_flag", "capture_result_available must be boolean", label)
                    for orientation_field in ("sensor_orientation_degrees", "jpeg_orientation_degrees"):
                        orientation = frame.get(orientation_field)
                        if not isinstance(orientation, int) or orientation < 0 or orientation > 359:
                            report.add("error", "invalid_frame_orientation", f"{orientation_field} must be an integer in [0, 359]", label)
                    if isinstance(camera_id, str) and camera_source == "unknown" and isinstance(clock_domain, str) and not clock_domain.endswith(camera_id):
                        report.add("error", "camera_clock_id_mismatch", "unknown camera clock domain must end with the camera ID", label)
                if frame.get("kind") not in FRAME_KINDS:
                    report.add("error", "invalid_frame_kind", "kind is not a supported frame kind", label)
                for dimension in ("width", "height"):
                    if not isinstance(frame.get(dimension), int) or frame.get(dimension, 0) <= 0:
                        report.add("error", "invalid_frame_dimensions", f"{dimension} must be a positive integer", label)
                relative_path = frame.get("relative_path")
                if isinstance(relative_path, str):
                    if relative_path in seen_paths:
                        report.add("error", "duplicate_frame_path", "frame file path must be unique", label)
                    seen_paths.add(relative_path)
                digest = frame.get("sha256")
                if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
                    report.add("error", "invalid_frame_checksum", "sha256 must contain 64 hexadecimal characters", label)
                try:
                    image_file = _resolve_inside(root, frame.get("relative_path"), must_exist=True)
                    if not image_file.is_file():
                        raise ValueError("frame path is not a regular file")
                    report.files_checked += 1
                    if isinstance(digest, str) and SHA256_RE.fullmatch(digest):
                        if sha256_file(image_file) != digest.lower():
                            report.add("error", "frame_checksum_mismatch", "frame SHA-256 does not match file bytes", str(frame.get("relative_path")))
                except (ValueError, FileNotFoundError, OSError) as exc:
                    report.add("error", "frame_path_invalid", str(exc), label)
            report.frames_checked = len(frames)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            report.add("error", "frame_index_invalid", str(exc), "metadata/frame_index.json")
    elif frame_stream.get("available"):
        report.add("error", "frame_index_missing", "frames stream is available but the frame index is missing", "metadata/frame_index.json")

    if frame_stream.get("available"):
        if frame_stream.get("path") != "metadata/frame_index.json":
            report.add("error", "unexpected_frame_index_path", "frames.path must reference metadata/frame_index.json", "manifest.json")
        if frame_stream.get("record_count") != len(frames):
            report.add("error", "frame_count_mismatch", "frames.record_count does not match frame index length", "manifest.json")
    elif frames:
        report.add("error", "frames_stream_not_declared", "frame index contains records but streams.frames is unavailable", "manifest.json")

    for stream_name in ("imu", "gnss"):
        stream = streams.get(stream_name, {}) if isinstance(streams, dict) else {}
        if isinstance(stream, dict) and stream.get("available") and str(stream.get("format", "")).startswith("csv-"):
            try:
                import csv
                csv_path = _resolve_inside(root, stream.get("path"), must_exist=True)
                with csv_path.open("r", encoding="utf-8", newline="") as handle:
                    reader = csv.DictReader(handle)
                    fieldnames = reader.fieldnames or []
                    if package_version == "0.2.0":
                        expected_columns = (
                            ["timestamp_ns", "sensor_type", "sensor_id", "clock_domain", "accuracy",
                             "x", "y", "z", "bias_x", "bias_y", "bias_z", "unit"]
                            if stream_name == "imu" else
                            ["elapsed_realtime_ns", "clock_domain", "elapsed_realtime_uncertainty_ns", "utc_time_ms",
                             "provider", "latitude_deg", "longitude_deg", "altitude_m", "altitude_reference",
                             "horizontal_accuracy_m", "vertical_accuracy_m", "speed_mps", "speed_accuracy_mps",
                             "bearing_deg", "bearing_accuracy_deg", "is_mock"]
                        )
                        if fieldnames != expected_columns:
                            report.add("error", "csv_header_mismatch",
                                       f"{stream_name} CSV columns do not match the UCP 0.2.0 contract",
                                       str(stream.get("path")))
                    data_rows = 0
                    last_gnss_timestamp = -1
                    last_imu_timestamp: dict[tuple[str, str], int] = {}
                    for row_number, row in enumerate(reader, start=2):
                        if not row or all(value in (None, "") for value in row.values()):
                            continue
                        data_rows += 1
                        if package_version != "0.2.0" or fieldnames != expected_columns:
                            continue

                        def required_int(field: str, minimum: int = 0) -> int | None:
                            try:
                                value = int(row.get(field, ""))
                            except (TypeError, ValueError):
                                report.add("error", "csv_invalid_integer", f"{field} must be an integer", f"{stream.get('path')}:{row_number}")
                                return None
                            if value < minimum:
                                report.add("error", "csv_integer_out_of_range", f"{field} must be >= {minimum}", f"{stream.get('path')}:{row_number}")
                                return None
                            return value

                        def optional_float(field: str, minimum: float | None = None, maximum: float | None = None) -> float | None:
                            raw = row.get(field)
                            if raw in (None, ""):
                                return None
                            try:
                                value = float(raw)
                            except (TypeError, ValueError):
                                report.add("error", "csv_invalid_float", f"{field} must be a finite number or empty", f"{stream.get('path')}:{row_number}")
                                return None
                            if not math.isfinite(value) or (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
                                report.add("error", "csv_float_out_of_range", f"{field} is outside its permitted range", f"{stream.get('path')}:{row_number}")
                                return None
                            return value

                        def required_float(field: str, minimum: float | None = None, maximum: float | None = None) -> float | None:
                            value = optional_float(field, minimum, maximum)
                            if row.get(field) in (None, ""):
                                report.add("error", "csv_missing_float", f"{field} must be present", f"{stream.get('path')}:{row_number}")
                            return value

                        path = f"{stream.get('path')}:{row_number}"
                        if stream_name == "imu":
                            timestamp = required_int("timestamp_ns", 1)
                            sensor_type = row.get("sensor_type") or ""
                            sensor_id = row.get("sensor_id") or ""
                            if sensor_type not in {"accelerometer", "gyroscope", "accelerometer_uncalibrated", "gyroscope_uncalibrated"}:
                                report.add("error", "csv_invalid_sensor_type", "unsupported IMU sensor_type", path)
                            if not sensor_id:
                                report.add("error", "csv_missing_sensor_id", "sensor_id must be non-empty", path)
                            if row.get("clock_domain") != "android_sensor_event_elapsed_realtime_ns":
                                report.add("error", "csv_imu_clock_domain_mismatch", "IMU samples must use the Android SensorEvent elapsed-realtime domain", path)
                            required_int("accuracy", -2_147_483_648)
                            for field in ("x", "y", "z"):
                                required_float(field)
                            bias_values = [row.get(field, "") for field in ("bias_x", "bias_y", "bias_z")]
                            if sensor_type.endswith("_uncalibrated"):
                                if any(value == "" for value in bias_values):
                                    report.add("error", "csv_missing_imu_bias", "uncalibrated IMU rows must include all three bias values", path)
                                for field in ("bias_x", "bias_y", "bias_z"):
                                    optional_float(field)
                            elif any(value != "" for value in bias_values):
                                report.add("error", "csv_unexpected_imu_bias", "calibrated IMU rows must not contain bias values", path)
                            expected_unit = "m/s^2" if sensor_type.startswith("accelerometer") else "rad/s"
                            if sensor_type in {"accelerometer", "accelerometer_uncalibrated", "gyroscope", "gyroscope_uncalibrated"} and row.get("unit") != expected_unit:
                                report.add("error", "csv_imu_unit_mismatch", f"{sensor_type} must use {expected_unit}", path)
                            if timestamp is not None and sensor_id:
                                key = (sensor_type, sensor_id)
                                previous = last_imu_timestamp.get(key, -1)
                                if timestamp <= previous:
                                    report.add("error", "csv_imu_non_monotonic", "timestamps must strictly increase within each IMU sensor stream", path)
                                last_imu_timestamp[key] = timestamp
                        else:
                            timestamp = required_int("elapsed_realtime_ns", 1)
                            required_int("utc_time_ms", 0)
                            if row.get("clock_domain") != "android_elapsed_realtime_ns":
                                report.add("error", "csv_gnss_clock_domain_mismatch", "GNSS fixes must use Android elapsed-realtime domain", path)
                            if not row.get("provider"):
                                report.add("error", "csv_missing_gnss_provider", "GNSS provider must be non-empty", path)
                            optional_float("elapsed_realtime_uncertainty_ns", 0.0)
                            required_float("latitude_deg", -90.0, 90.0)
                            required_float("longitude_deg", -180.0, 180.0)
                            altitude = optional_float("altitude_m")
                            if altitude is None and row.get("altitude_reference") != "unknown":
                                report.add("error", "csv_gnss_altitude_reference_mismatch", "missing altitude must use altitude_reference=unknown", path)
                            if altitude is not None and row.get("altitude_reference") != "WGS84_ELLIPSOID":
                                report.add("error", "csv_gnss_altitude_reference_mismatch", "Android Location altitude must be labelled WGS84_ELLIPSOID", path)
                            for field in ("horizontal_accuracy_m", "vertical_accuracy_m", "speed_mps", "speed_accuracy_mps", "bearing_accuracy_deg"):
                                optional_float(field, 0.0)
                            optional_float("bearing_deg", 0.0, 360.0)
                            mock_value = row.get("is_mock")
                            if not isinstance(mock_value, str) or mock_value.lower() not in {"true", "false"}:
                                report.add("error", "csv_invalid_mock_flag", "is_mock must be true or false", path)
                            if timestamp is not None:
                                if timestamp <= last_gnss_timestamp:
                                    report.add("error", "csv_gnss_non_monotonic", "GNSS elapsed-realtime timestamps must strictly increase", path)
                                last_gnss_timestamp = timestamp
                if data_rows != stream.get("record_count"):
                    severity = "error" if session.get("status") == "closed" else "warning"
                    report.add(severity, "csv_stream_count_mismatch",
                               f"{stream_name}.record_count is {stream.get('record_count')} but CSV contains {data_rows} data rows",
                               str(stream.get("path")))
            except (OSError, ValueError, csv.Error) as exc:
                report.add("error", "csv_stream_invalid", str(exc), str(stream.get("path")))

    if session.get("status") == "closed" and not frames:
        report.add("error", "closed_session_empty", "closed UCP session must contain at least one indexed frame", "manifest.json")

    # Detect image files written before a crash but never committed to the frame index.
    indexed_paths = {frame.get("relative_path") for frame in frames if isinstance(frame, dict)}
    frames_root = root / "frames"
    if frames_root.is_dir():
        for image_path in frames_root.rglob("*"):
            if image_path.is_symlink():
                report.add("error", "frame_symlink", "symlinks are forbidden below frames/", image_path.relative_to(root).as_posix())
                continue
            if image_path.is_file():
                relative = image_path.relative_to(root).as_posix()
                if relative not in indexed_paths:
                    severity = "error" if session.get("status") == "closed" else "warning"
                    report.add(severity, "orphan_frame_file", "image exists in frames/ but is not present in the frame index", relative)

    integrity = manifest.get("integrity", {})
    checksum_file = integrity.get("checksum_file") if isinstance(integrity, dict) else None
    try:
        checksum_path = _resolve_inside(root, checksum_file, must_exist=True)
        if not checksum_path.is_file():
            raise ValueError("checksum_file must reference a regular file")
        entries = _parse_checksum_file(checksum_path)
        listed: set[str] = set()
        for expected, relative in entries:
            if relative == checksum_file:
                report.add("error", "checksum_self_reference", "checksum file must not include itself", relative)
                continue
            try:
                file_path = _resolve_inside(root, relative, must_exist=True)
                if not file_path.is_file():
                    raise ValueError("checksum entry does not reference a regular file")
                actual = sha256_file(file_path)
                listed.add(relative)
                report.files_checked += 1
                if actual != expected:
                    report.add("error", "checksum_mismatch", f"SHA-256 mismatch (expected {expected}, got {actual})", relative)
            except (ValueError, FileNotFoundError, OSError) as exc:
                report.add("error", "checksum_path_invalid", str(exc), relative)

        if integrity.get("verified") is True:
            actual_files: set[str] = set()
            for current_root, dirnames, filenames in os.walk(root, followlinks=False):
                current = Path(current_root)
                for dirname in list(dirnames):
                    if (current / dirname).is_symlink():
                        report.add("error", "symlink_directory", "symlink directories are forbidden", str((current / dirname).relative_to(root)))
                for filename in filenames:
                    file_path = current / filename
                    relative = file_path.relative_to(root).as_posix()
                    if file_path.is_symlink():
                        report.add("error", "symlink_file", "symlink files are forbidden", relative)
                    elif relative != checksum_file:
                        actual_files.add(relative)
            for relative in sorted(actual_files - listed):
                report.add("error", "unlisted_file", "file is not covered by checksums.sha256", relative)
            for relative in sorted(listed - actual_files):
                report.add("error", "stale_checksum_entry", "checksum references a file not present in the package", relative)
        elif integrity.get("verified") is not True:
            report.add("warning", "integrity_not_finalized", "checksums have not been marked as fully verified")
    except (ValueError, FileNotFoundError, OSError) as exc:
        report.add("error", "checksum_file_invalid", str(exc), str(checksum_file) if checksum_file else "manifest.json")

    coordinate_reference = manifest.get("coordinate_reference")
    if not isinstance(coordinate_reference, dict):
        report.add("error", "invalid_coordinate_reference", "coordinate_reference must be an object", "manifest.json")
        coordinate_reference = {}
    if coordinate_reference.get("height_reference") in (None, "", "unknown"):
        report.add("warning", "unknown_vertical_datum", "Vertical datum is unknown; do not fuse GNSS heights with PNOA heights yet", "manifest.json")
    time_model = manifest.get("time_model")
    if not isinstance(time_model, dict):
        report.add("error", "invalid_time_model", "time_model must be an object", "manifest.json")
        time_model = {}
    if not time_model.get("utc_mapping_available", False):
        report.add("warning", "no_utc_clock_mapping", "Only monotonic timestamps are available; cross-session UTC alignment is not established", "manifest.json")
    return report


def inspect_session(session_root: Path) -> dict[str, Any]:
    root = session_root.expanduser().resolve(strict=True)
    manifest = _load_manifest(root)
    frame_index_path = root / "metadata/frame_index.json"
    frames = _read_json(frame_index_path).get("frames", []) if frame_index_path.is_file() else []
    return {
        "session_root": str(root),
        "session_id": manifest.get("session", {}).get("session_id"),
        "status": manifest.get("session", {}).get("status"),
        "created_utc": manifest.get("session", {}).get("created_utc"),
        "closed_utc": manifest.get("session", {}).get("closed_utc"),
        "device": manifest.get("device", {}),
        "horizontal_epsg": manifest.get("coordinate_reference", {}).get("project_horizontal_epsg"),
        "height_reference": manifest.get("coordinate_reference", {}).get("height_reference"),
        "frame_count": len(frames),
        "first_frame_timestamp_ns": (frames[0].get("timestamp_monotonic_ns", frames[0].get("camera_timestamp_ns")) if frames else None),
        "last_frame_timestamp_ns": (frames[-1].get("timestamp_monotonic_ns", frames[-1].get("camera_timestamp_ns")) if frames else None),
        "frame_timestamp_semantics": ("legacy_monotonic" if manifest.get("ucp_version") == "0.1.0" else "camera_sensor_timestamp"),
        "integrity_verified": manifest.get("integrity", {}).get("verified"),
    }
