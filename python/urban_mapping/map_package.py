"""Versioned UrbanMap release creation and integrity validation.

This module packages already-produced tile assets. It does not generate point
clouds, terrain or meshes; those belong to the PNOA/reconstruction pipeline.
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
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

MAP_SCHEMA_VERSION = "0.1.0"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
TILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_json(path: Path, payload: Any) -> None:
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
        Path(temporary_name).unlink(missing_ok=True)
        raise


def _safe_relative(value: Any) -> PurePosixPath:
    if not isinstance(value, str) or not value.strip() or "\\" in value or "\x00" in value:
        raise ValueError("relative path must be a non-empty POSIX path")
    posix = PurePosixPath(value)
    windows = PureWindowsPath(value)
    if (posix.is_absolute() or windows.is_absolute() or windows.drive or not posix.parts
            or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ValueError("absolute paths and path traversal are forbidden")
    return posix


def _load_manifest(root: Path) -> dict[str, Any]:
    path = root / "map_manifest.json"
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError("map_manifest.json is missing or is a symbolic link")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("map_manifest.json must contain a JSON object")
    return payload


def create_map_release(
    release_root: Path,
    *,
    project_id: str,
    version: str,
    horizontal_epsg: int,
    vertical_datum: str,
    tile_scheme_id: str,
    tile_size_m: float,
    origin_easting_m: float,
    origin_northing_m: float,
    minimum_reader_version: str = MAP_SCHEMA_VERSION,
    description: str = "",
) -> dict[str, Any]:
    """Create an empty, open map release. Existing paths are never overwritten."""
    if not all(isinstance(value, str) and value.strip() for value in (project_id, version, tile_scheme_id)):
        raise ValueError("project_id, version and tile_scheme_id must be non-empty strings")
    try:
        project_uuid = str(uuid.UUID(project_id))
    except ValueError as exc:
        raise ValueError("project_id must be a valid UUID") from exc
    if horizontal_epsg <= 0 or tile_size_m <= 0:
        raise ValueError("horizontal EPSG and tile_size_m must be positive")
    if not all(math.isfinite(value) for value in (tile_size_m, origin_easting_m, origin_northing_m)):
        raise ValueError("tile scheme values must be finite")

    root = release_root.expanduser().absolute()
    if root.exists():
        raise FileExistsError(f"refusing to overwrite existing release: {root}")
    (root / "tiles").mkdir(parents=True, exist_ok=False)
    manifest: dict[str, Any] = {
        "schema_version": MAP_SCHEMA_VERSION,
        "project_id": project_uuid,
        "release_id": str(uuid.uuid4()),
        "version": version,
        "created_utc": _utc_now(),
        "description": description,
        "crs": {
            "horizontal_epsg": horizontal_epsg,
            "vertical_datum": vertical_datum,
            "units": "metre",
        },
        "tile_scheme": {
            "scheme_id": tile_scheme_id,
            "tile_size_m": tile_size_m,
            "grid_origin": {
                "easting_m": origin_easting_m,
                "northing_m": origin_northing_m,
            },
            "level_semantics": "level 0 uses tile_size_m; each higher level halves tile width and height",
            "boundary_rule": "floor; an exact grid boundary belongs to the tile on its positive side",
        },
        "minimum_reader_version": minimum_reader_version,
        "tiles": [],
        "integrity": {
            "algorithm": "SHA-256",
            "checksum_file": "checksums.sha256",
            "verified": False,
        },
    }
    try:
        _atomic_json(root / "map_manifest.json", manifest)
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return manifest


def add_tile_asset(release_root: Path, source_file: Path, *, tile_id: str, layers: list[str]) -> dict[str, Any]:
    """Copy one already-generated tile asset into an open release."""
    if not TILE_ID_RE.fullmatch(tile_id):
        raise ValueError("tile_id must use 1-128 letters, digits, dot, underscore or hyphen")
    if not isinstance(layers, list) or not layers or any(not isinstance(item, str) or not item.strip() for item in layers):
        raise ValueError("at least one non-empty string layer name is required")
    if len(set(layers)) != len(layers):
        raise ValueError("layer names must be unique")

    root = release_root.expanduser().resolve(strict=True)
    manifest = _load_manifest(root)
    if manifest.get("schema_version") != MAP_SCHEMA_VERSION:
        raise ValueError(f"unsupported map schema: {manifest.get('schema_version')}")
    if manifest.get("integrity", {}).get("verified") is True:
        raise ValueError("release is finalized; create a new release instead of modifying it")
    tiles = manifest.get("tiles")
    if not isinstance(tiles, list):
        raise ValueError("map manifest tiles must be an array")
    if any(item.get("tile_id") == tile_id for item in tiles if isinstance(item, dict)):
        raise ValueError(f"tile already exists in release: {tile_id}")

    source_input = source_file.expanduser().absolute()
    if source_input.is_symlink():
        raise ValueError("tile source must not be a symbolic link")
    source = source_input.resolve(strict=True)
    if not source.is_file():
        raise ValueError("tile source must be a regular file")
    suffix = source.suffix.lower()
    if not suffix or len(suffix) > 12:
        raise ValueError("tile source must have a short file extension")

    relative_path = f"tiles/{tile_id}{suffix}"
    relative = _safe_relative(relative_path)
    destination = root.joinpath(*relative.parts)
    if destination.exists():
        raise FileExistsError(f"tile destination already exists: {relative_path}")
    temporary = destination.with_name(destination.name + ".tmp")
    try:
        shutil.copyfile(source, temporary)
        with temporary.open("r+b") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
        tile_record = {
            "tile_id": tile_id,
            "relative_path": relative_path,
            "sha256": _sha256(destination),
            "layers": layers,
        }
        tiles.append(tile_record)
        manifest["integrity"]["verified"] = False
        checksum_name = manifest["integrity"].get("checksum_file", "checksums.sha256")
        checksum_relative = _safe_relative(checksum_name)
        if checksum_relative.as_posix() != "checksums.sha256":
            raise ValueError("checksum_file must be checksums.sha256 in the release root")
        (root / "checksums.sha256").unlink(missing_ok=True)
        _atomic_json(root / "map_manifest.json", manifest)
        return tile_record
    except Exception:
        temporary.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        raise


def _write_checksums(root: Path, checksum_relative: str) -> int:
    relative = _safe_relative(checksum_relative)
    checksum_path = root.joinpath(*relative.parts)
    entries: list[tuple[str, str]] = []
    for current_root, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(current_root)
        for name in list(dirnames) + filenames:
            candidate = current / name
            if candidate.is_symlink():
                raise ValueError(f"symbolic links are forbidden in release: {candidate.relative_to(root)}")
        for filename in filenames:
            path = current / filename
            if path.resolve() == checksum_path.resolve(strict=False):
                continue
            entries.append((path.relative_to(root).as_posix(), _sha256(path)))
    entries.sort(key=lambda item: item[0])
    content = "".join(f"{digest}  {name}\n" for name, digest in entries)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{checksum_path.name}.", suffix=".tmp", dir=checksum_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, checksum_path)
    except Exception:
        Path(temporary_name).unlink(missing_ok=True)
        raise
    return len(entries)


def _parse_checksums(path: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if (len(line) < 67 or not SHA256_RE.fullmatch(line[:64])
                or line[64:66] != "  "):
            raise ValueError(f"invalid checksum line {line_number}")
        digest, relative = line[:64], line[66:].strip()
        _safe_relative(relative)
        if relative in seen:
            raise ValueError(f"duplicate checksum path: {relative}")
        seen.add(relative)
        entries.append((digest, relative))
    return entries


def validate_map_release(release_root: Path) -> dict[str, Any]:
    """Validate tile references and checksums without changing the release."""
    root = release_root.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("map release root must be a directory")
    issues: list[dict[str, str]] = []
    files_checked = 0
    try:
        manifest = _load_manifest(root)
        required_fields = {"schema_version", "project_id", "release_id", "version", "created_utc",
                           "crs", "tile_scheme", "minimum_reader_version", "tiles", "integrity"}
        missing_fields = sorted(required_fields - manifest.keys())
        if missing_fields:
            issues.append({"severity": "error", "code": "manifest_missing_fields",
                           "message": "manifest missing: " + ", ".join(missing_fields)})
        if manifest.get("schema_version") != MAP_SCHEMA_VERSION:
            issues.append({"severity": "error", "code": "unsupported_schema", "message": "unsupported map schema version"})
        try:
            uuid.UUID(manifest.get("project_id", ""))
            uuid.UUID(manifest.get("release_id", ""))
        except (ValueError, TypeError, AttributeError):
            issues.append({"severity": "error", "code": "invalid_release_uuid",
                           "message": "project_id and release_id must be UUIDs"})
        crs = manifest.get("crs")
        if (not isinstance(crs, dict) or isinstance(crs.get("horizontal_epsg"), bool)
                or not isinstance(crs.get("horizontal_epsg"), int) or crs.get("horizontal_epsg", 0) <= 0
                or crs.get("units") != "metre" or not isinstance(crs.get("vertical_datum"), str)
                or not crs.get("vertical_datum")):
            issues.append({"severity": "error", "code": "invalid_crs", "message": "CRS metadata is incomplete or invalid"})
        tile_scheme = manifest.get("tile_scheme")
        if (not isinstance(tile_scheme, dict) or not isinstance(tile_scheme.get("scheme_id"), str)
                or not tile_scheme.get("scheme_id") or not isinstance(tile_scheme.get("tile_size_m"), (int, float))
                or not math.isfinite(tile_scheme.get("tile_size_m", float("nan")))
                or tile_scheme.get("tile_size_m", 0) <= 0
                or not isinstance(tile_scheme.get("grid_origin"), dict)
                or not all(isinstance(tile_scheme.get("grid_origin", {}).get(axis), (int, float))
                           and math.isfinite(tile_scheme.get("grid_origin", {}).get(axis))
                           for axis in ("easting_m", "northing_m"))):
            issues.append({"severity": "error", "code": "invalid_tile_scheme", "message": "tile scheme metadata is incomplete or invalid"})
        if not isinstance(manifest.get("version"), str) or not manifest.get("version"):
            issues.append({"severity": "error", "code": "invalid_release_version", "message": "release version must be non-empty"})
        try:
            created_value = manifest.get("created_utc")
            if not isinstance(created_value, str) or "T" not in created_value:
                raise ValueError("created_utc must be a date-time")
            parsed_created = datetime.fromisoformat(created_value.replace("Z", "+00:00"))
            if parsed_created.tzinfo is None:
                raise ValueError("created_utc must declare a UTC offset")
        except ValueError:
            issues.append({"severity": "error", "code": "invalid_created_utc", "message": "created_utc must be a timezone-aware ISO 8601 date-time"})
        if not isinstance(manifest.get("minimum_reader_version"), str) or not manifest.get("minimum_reader_version"):
            issues.append({"severity": "error", "code": "invalid_minimum_reader_version", "message": "minimum_reader_version must be non-empty"})
        if not isinstance(manifest.get("tiles"), list):
            raise ValueError("map manifest tiles must be an array")
        seen_ids: set[str] = set()
        seen_paths: set[str] = set()
        for index, tile in enumerate(manifest["tiles"]):
            if not isinstance(tile, dict):
                issues.append({"severity": "error", "code": "invalid_tile_record", "message": f"tiles[{index}] is not an object"})
                continue
            tile_id = tile.get("tile_id")
            relative_value = tile.get("relative_path")
            digest = tile.get("sha256")
            if not isinstance(tile_id, str) or not TILE_ID_RE.fullmatch(tile_id) or tile_id in seen_ids:
                issues.append({"severity": "error", "code": "invalid_or_duplicate_tile_id", "message": f"invalid or duplicate tile ID at tiles[{index}]"})
            else:
                seen_ids.add(tile_id)
            layers = tile.get("layers")
            if (not isinstance(layers, list) or not layers
                    or any(not isinstance(layer, str) or not layer.strip() for layer in layers)
                    or len(set(layers)) != len(layers)):
                issues.append({"severity": "error", "code": "invalid_tile_layers",
                               "message": f"tiles[{index}] has invalid layers"})
            try:
                relative = _safe_relative(relative_value)
                if not relative.as_posix().startswith("tiles/"):
                    raise ValueError("tile assets must be stored under tiles/")
                relative_string = relative.as_posix()
                if relative_string in seen_paths:
                    raise ValueError("duplicate relative path")
                seen_paths.add(relative_string)
                candidate = root.joinpath(*relative.parts)
                current = root
                for part in relative.parts:
                    current = current / part
                    if current.is_symlink():
                        raise ValueError("symbolic links are forbidden")
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(root)
                if not resolved.is_file():
                    raise ValueError("tile asset is not a regular file")
            except (ValueError, OSError) as exc:
                issues.append({"severity": "error", "code": "tile_path_invalid", "message": f"tiles[{index}]: {exc}"})
                continue
            if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest.lower()):
                issues.append({"severity": "error", "code": "invalid_tile_hash", "message": f"tiles[{index}] has invalid SHA-256"})
            elif _sha256(resolved) != digest.lower():
                issues.append({"severity": "error", "code": "tile_hash_mismatch", "message": f"SHA-256 mismatch for {relative_string}"})
            files_checked += 1
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        issues.append({"severity": "error", "code": "manifest_invalid", "message": str(exc)})
        manifest = {}

    checksum_entries: list[tuple[str, str]] = []
    checksum_name = manifest.get("integrity", {}).get("checksum_file", "checksums.sha256") if isinstance(manifest.get("integrity"), dict) else "checksums.sha256"
    try:
        checksum_relative = _safe_relative(checksum_name)
        if checksum_relative.as_posix() != "checksums.sha256":
            raise ValueError("checksum_file must be checksums.sha256 in the release root")
        checksum_path = root.joinpath(*checksum_relative.parts)
        if checksum_path.is_symlink() or not checksum_path.is_file():
            raise ValueError("checksums.sha256 is missing or is a symbolic link")
        checksum_entries = _parse_checksums(checksum_path)
        expected = {name: digest for digest, name in checksum_entries}
        actual_files: set[str] = set()
        for current_root, dirnames, filenames in os.walk(root, followlinks=False):
            current = Path(current_root)
            for name in list(dirnames) + filenames:
                if (current / name).is_symlink():
                    issues.append({"severity": "error", "code": "symlink_in_release", "message": f"symbolic link found: {(current / name).relative_to(root)}"})
            for filename in filenames:
                path = current / filename
                relative = path.relative_to(root).as_posix()
                if relative != checksum_relative.as_posix():
                    actual_files.add(relative)
        for relative in sorted(actual_files - expected.keys()):
            issues.append({"severity": "error", "code": "file_not_checksummed", "message": f"file missing from checksums.sha256: {relative}"})
        referenced_tile_paths = seen_paths
        actual_tile_paths = {name for name in actual_files if name.startswith("tiles/")}
        for relative in sorted(actual_tile_paths - referenced_tile_paths):
            issues.append({"severity": "error", "code": "orphan_tile_asset",
                           "message": f"tile asset is not referenced by manifest: {relative}"})
        for relative in sorted(expected.keys() - actual_files):
            issues.append({"severity": "error", "code": "checksum_file_missing", "message": f"checksum entry points to missing file: {relative}"})
        for digest, relative in checksum_entries:
            path = root.joinpath(*_safe_relative(relative).parts)
            if path.is_file() and _sha256(path) != digest:
                issues.append({"severity": "error", "code": "package_hash_mismatch", "message": f"package checksum mismatch: {relative}"})
            else:
                files_checked += 1
    except (OSError, ValueError) as exc:
        issues.append({"severity": "error", "code": "checksums_invalid", "message": str(exc)})

    integrity = manifest.get("integrity", {}) if isinstance(manifest, dict) else {}
    if not isinstance(integrity, dict) or integrity.get("verified") is not True:
        issues.append({"severity": "warning", "code": "release_not_finalized", "message": "release integrity is not marked finalized"})
    elif not isinstance(manifest.get("tiles"), list) or not manifest.get("tiles"):
        issues.append({"severity": "error", "code": "empty_finalized_release",
                       "message": "a finalized release must contain at least one tile asset"})
    errors = [issue for issue in issues if issue["severity"] == "error"]
    return {
        "release_root": str(root),
        "valid": not errors,
        "finalized": isinstance(integrity, dict) and integrity.get("verified") is True,
        "tiles": len(manifest.get("tiles", [])) if isinstance(manifest, dict) and isinstance(manifest.get("tiles"), list) else 0,
        "files_checked": files_checked,
        "issues": issues,
    }


def finalize_map_release(release_root: Path) -> dict[str, Any]:
    """Mark a release finalized, write checksums and verify it; roll back on failure."""
    root = release_root.expanduser().resolve(strict=True)
    manifest = _load_manifest(root)
    integrity = manifest.get("integrity")
    if not isinstance(integrity, dict):
        raise ValueError("manifest integrity object is missing")
    if integrity.get("verified") is True:
        raise ValueError("release is already finalized")
    checksum_name = integrity.get("checksum_file", "checksums.sha256")
    checksum_relative = _safe_relative(checksum_name)
    if checksum_relative.as_posix() != "checksums.sha256":
        raise ValueError("checksum_file must be checksums.sha256 in the release root")
    tiles = manifest.get("tiles")
    if not isinstance(tiles, list) or not tiles:
        raise ValueError("refusing to finalize a map release with no tile assets")
    integrity["verified"] = True
    _atomic_json(root / "map_manifest.json", manifest)
    try:
        _write_checksums(root, checksum_name)
        report = validate_map_release(root)
        if not report["valid"]:
            manifest["integrity"]["verified"] = False
            _atomic_json(root / "map_manifest.json", manifest)
            _write_checksums(root, checksum_name)
        return report
    except Exception:
        manifest["integrity"]["verified"] = False
        _atomic_json(root / "map_manifest.json", manifest)
        _write_checksums(root, checksum_name)
        raise
