"""Local inventory of downloaded PNOA/LAS/LAZ source assets.

The scanner records file facts and preserves user-entered provenance. It does
not infer acquisition epoch, CRS, vertical datum or license from filenames.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

FIELDS = [
    "asset_id", "filename", "source_url", "downloaded_utc", "survey_epoch", "tile_id",
    "product_type", "horizontal_crs", "vertical_datum", "classification", "sha256",
    "license", "attribution", "notes",
]
NAMESPACE = uuid.UUID("bc0c2d12-f244-4ba1-b9fc-5d1a58834066")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _read_existing(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "filename" not in reader.fieldnames:
            raise ValueError(f"inventory CSV has no filename column: {path}")
        return {row["filename"]: {key: (value or "") for key, value in row.items()} for row in reader}


def _pdal_summary(pdal_executable: str, source: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        result = subprocess.run(
            [pdal_executable, "info", "--summary", str(source)],
            check=True,
            capture_output=True,
            text=True,
            timeout=300,
        )
        return json.loads(result.stdout), None
    except FileNotFoundError:
        return None, f"PDAL executable not found: {pdal_executable}"
    except subprocess.TimeoutExpired:
        return None, "PDAL info timed out after 300 seconds"
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        return None, f"PDAL info failed (exit {exc.returncode}): {detail[:500]}"
    except json.JSONDecodeError as exc:
        return None, f"PDAL info returned invalid JSON: {exc}"


def scan_inventory(
    source_root: Path,
    inventory_csv: Path,
    *,
    inspect_with_pdal: bool = True,
    pdal_executable: str = "pdal",
    metadata_directory: Path | None = None,
) -> dict[str, Any]:
    """Scan local LAS/LAZ files, preserving existing metadata keyed by filename."""
    requested_root = source_root.expanduser()
    requested_root.mkdir(parents=True, exist_ok=True)
    root = requested_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError(f"source root is not a directory: {root}")
    inventory_path = inventory_csv.expanduser().absolute()
    existing = _read_existing(inventory_path)
    metadata_root = metadata_directory.expanduser().absolute() if metadata_directory else None
    if metadata_root is not None:
        metadata_root.mkdir(parents=True, exist_ok=True)

    pdal_path = shutil.which(pdal_executable) if inspect_with_pdal else None
    scanned_utc = utc_now_iso()
    records: list[dict[str, str]] = []
    metadata_written = 0
    pdal_errors: list[str] = []

    source_files = sorted(
        path for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in {".las", ".laz"} and not path.is_symlink()
    )
    for source in source_files:
        relative = source.relative_to(root).as_posix()
        prior = existing.get(relative, {})
        digest = sha256_file(source)
        stable_id = prior.get("asset_id") or str(uuid.uuid5(NAMESPACE, relative))
        record = {field: prior.get(field, "") for field in FIELDS}
        record.update({
            "asset_id": stable_id,
            "filename": relative,
            "product_type": record["product_type"] or f"{source.suffix[1:].upper()} point cloud",
            "sha256": digest,
        })

        # Replace generated audit notes on every scan instead of accumulating
        # duplicate markers. User-entered notes and provenance remain intact.
        previous_notes = [part.strip() for part in record.get("notes", "").split(";") if part.strip()]
        generated_prefixes = ("inventory_size_bytes=", "inventory_scanned_utc=", "pdal_summary=")
        notes = [part for part in previous_notes
                 if not part.startswith(generated_prefixes)
                 and part not in {"survey_epoch_not_inferred",
                                  "CRS_or_vertical_datum_requires_metadata_inspection",
                                  "pdal_not_installed_metadata_not_inspected",
                                  "pdal_inspection_failed"}]
        notes.extend([f"inventory_size_bytes={source.stat().st_size}",
                      f"inventory_scanned_utc={scanned_utc}"])
        if not record.get("survey_epoch"):
            notes.append("survey_epoch_not_inferred")
        if not record.get("horizontal_crs") or not record.get("vertical_datum"):
            notes.append("CRS_or_vertical_datum_requires_metadata_inspection")

        if inspect_with_pdal:
            if pdal_path:
                summary, error = _pdal_summary(pdal_path, source)
                if summary is not None and metadata_root is not None:
                    metadata_path = metadata_root / f"{digest[:20]}.json"
                    payload = {
                        "asset_id": stable_id,
                        "relative_path": relative,
                        "file_sha256": digest,
                        "inspected_utc": scanned_utc,
                        "tool": "pdal info --summary",
                        "summary": summary,
                    }
                    _atomic_json(metadata_path, payload)
                    metadata_written += 1
                    notes.append(f"pdal_summary={metadata_path.name}")
                if error:
                    pdal_errors.append(f"{relative}: {error}")
                    notes.append("pdal_inspection_failed")
            else:
                notes.append("pdal_not_installed_metadata_not_inspected")
        record["notes"] = "; ".join(notes)
        records.append(record)

    # Preserve pre-existing rows for files not currently under source_root. This
    # permits a single CSV to track several mounted storage locations.
    present_names = {record["filename"] for record in records}
    for filename, prior in existing.items():
        if filename not in present_names:
            records.append({field: prior.get(field, "") for field in FIELDS})
    records.sort(key=lambda row: row["filename"])

    inventory_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{inventory_path.name}.", suffix=".tmp", dir=inventory_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(records)
            handle.flush()
            os.fsync(handle.fileno())
        Path(temporary_name).replace(inventory_path)
    except Exception:
        Path(temporary_name).unlink(missing_ok=True)
        raise

    return {
        "source_root": str(root),
        "inventory_csv": str(inventory_path),
        "assets_scanned": len(source_files),
        "records_in_inventory": len(records),
        "pdal_available": bool(pdal_path) if inspect_with_pdal else None,
        "pdal_metadata_files_written": metadata_written,
        "pdal_errors": pdal_errors,
    }


def _atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        Path(temporary_name).replace(path)
    except Exception:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def audit_inventory(
    source_root: Path,
    inventory_csv: Path,
    *,
    verify_hashes: bool = False,
) -> dict[str, Any]:
    """Audit inventory rows against one mounted source root. Never modifies files.

    Rows belonging to another drive/root are reported as missing from this
    selected root, not deleted or rewritten. Hash recomputation is opt-in.
    """
    root = source_root.expanduser().resolve(strict=False)
    if root.exists() and not root.is_dir():
        raise ValueError(f"source root is not a directory: {root}")
    inventory = inventory_csv.expanduser().resolve(strict=True)
    with inventory.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "filename" not in reader.fieldnames:
            raise ValueError(f"inventory CSV has no filename column: {inventory}")
        rows = [{key: (value or "") for key, value in row.items()} for row in reader]
    issues: list[dict[str, str]] = []
    if not root.exists():
        issues.append({"severity": "warning", "code": "selected_root_missing",
                       "message": f"selected source root does not exist yet: {root}"})
    metadata_fields = [
        "source_url", "downloaded_utc", "survey_epoch", "tile_id",
        "product_type", "horizontal_crs", "vertical_datum", "classification",
        "license", "attribution",
    ]
    metadata_gaps = {field: 0 for field in metadata_fields}
    survey_epochs: dict[str, int] = {}
    tiles: dict[str, int] = {}
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    local_files_found = 0
    missing_files = 0
    local_bytes = 0
    verified_hashes = 0

    for row_number, row in enumerate(rows, start=2):
        filename = row.get("filename", "").strip()
        asset_id = row.get("asset_id", "").strip()
        if not filename:
            issues.append({"severity": "error", "code": "empty_filename",
                           "message": f"row {row_number} has no filename"})
            continue
        if filename in seen_names:
            issues.append({"severity": "error", "code": "duplicate_filename",
                           "message": f"duplicate inventory filename: {filename}"})
        seen_names.add(filename)
        if asset_id:
            if asset_id in seen_ids:
                issues.append({"severity": "error", "code": "duplicate_asset_id",
                               "message": f"duplicate asset_id: {asset_id}"})
            seen_ids.add(asset_id)
        else:
            issues.append({"severity": "warning", "code": "missing_asset_id",
                           "message": f"{filename}: asset_id is empty"})

        for field in metadata_fields:
            if not row.get(field, "").strip():
                metadata_gaps[field] += 1

        epoch = row.get("survey_epoch", "").strip() or "unknown"
        survey_epochs[epoch] = survey_epochs.get(epoch, 0) + 1
        tile_id = row.get("tile_id", "").strip()
        if tile_id:
            tiles[tile_id] = tiles.get(tile_id, 0) + 1

        try:
            if "\\" in filename or "\x00" in filename:
                raise ValueError("path must use POSIX separators and contain no NUL bytes")
            relative = PurePosixPath(filename)
            windows_path = PureWindowsPath(filename)
            if (relative.is_absolute() or windows_path.is_absolute() or windows_path.drive
                    or not relative.parts or any(part in ("", ".", "..") for part in filename.split("/"))):
                raise ValueError("absolute paths and path traversal are forbidden")
            candidate = root.joinpath(*relative.parts)
            # Refuse symbolic links anywhere in the path.
            current = root
            for part in relative.parts:
                current = current / part
                if current.is_symlink():
                    raise ValueError("symbolic links are not allowed")
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(root)
            if not resolved.is_file():
                raise FileNotFoundError(filename)
        except FileNotFoundError:
            missing_files += 1
            issues.append({"severity": "warning", "code": "file_missing_from_root",
                           "message": f"{filename}: not present under selected root {root}"})
            continue
        except (ValueError, OSError) as exc:
            issues.append({"severity": "error", "code": "unsafe_or_invalid_path",
                           "message": f"{filename}: {exc}"})
            continue

        local_files_found += 1
        size = resolved.stat().st_size
        local_bytes += size
        recorded_hash = row.get("sha256", "").strip().lower()
        if not SHA256_RE.fullmatch(recorded_hash):
            issues.append({"severity": "warning", "code": "invalid_or_missing_sha256",
                           "message": f"{filename}: no valid SHA-256 is recorded"})
        elif verify_hashes:
            actual_hash = sha256_file(resolved)
            verified_hashes += 1
            if actual_hash != recorded_hash:
                issues.append({"severity": "error", "code": "sha256_mismatch",
                               "message": f"{filename}: recorded SHA-256 does not match the file"})

    for field, missing_count in metadata_gaps.items():
        if missing_count:
            issues.append({"severity": "warning", "code": "metadata_incomplete",
                           "message": f"{field}: missing in {missing_count} of {len(rows)} inventory rows"})

    return {
        "inventory_csv": str(inventory),
        "source_root": str(root),
        "records": len(rows),
        "local_files_found": local_files_found,
        "missing_files": missing_files,
        "local_bytes": local_bytes,
        "hashes_recomputed": verified_hashes,
        "metadata_gaps": metadata_gaps,
        "survey_epochs": dict(sorted(survey_epochs.items())),
        "tiles": dict(sorted(tiles.items())),
        "issues": issues,
    }
