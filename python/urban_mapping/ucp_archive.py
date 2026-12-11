"""Safe, transactional import of Android-exported UCP ZIP packages."""
from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from .ucp import ValidationReport, validate_session


@dataclass
class UcpArchiveImportResult:
    archive_path: str
    destination: str
    session_id: str
    ucp_version: str
    session_status: str
    files_extracted: int
    validation: ValidationReport

    def to_dict(self) -> dict[str, Any]:
        return {
            "archive_path": self.archive_path,
            "destination": self.destination,
            "session_id": self.session_id,
            "ucp_version": self.ucp_version,
            "session_status": self.session_status,
            "files_extracted": self.files_extracted,
            "validation": self.validation.to_dict(),
        }


def _normalise_member_name(name: str) -> tuple[PurePosixPath, bool]:
    """Return a safe relative ZIP path and whether the member is a directory."""
    if not name or "\x00" in name or "\\" in name:
        raise ValueError(f"unsafe ZIP member name: {name!r}")
    is_directory = name.endswith("/")
    raw = name[:-1] if is_directory else name
    posix = PurePosixPath(raw)
    windows = PureWindowsPath(raw)
    parts = raw.split("/")
    windows_reserved = {"CON", "PRN", "AUX", "NUL"} | {
        f"COM{number}" for number in range(1, 10)
    } | {f"LPT{number}" for number in range(1, 10)}
    if (not raw or posix.is_absolute() or windows.is_absolute() or windows.drive
            or any(part in ("", ".", "..") for part in parts)
            or any(":" in part or part.endswith((".", " "))
                   or part.split(".", 1)[0].upper() in windows_reserved for part in parts)):
        raise ValueError(f"unsafe ZIP member path: {name!r}")
    return posix, is_directory


def _archive_layout(infos: list[zipfile.ZipInfo]) -> tuple[str, list[tuple[zipfile.ZipInfo, PurePosixPath, bool]]]:
    """Require one session root (Android ZIPs contain <session-name>/...)."""
    prepared: list[tuple[zipfile.ZipInfo, PurePosixPath, bool]] = []
    seen: set[str] = set()
    manifest_roots: set[str] = set()
    top_level: set[str] = set()
    for info in infos:
        path, is_directory = _normalise_member_name(info.filename)
        key = path.as_posix().casefold()
        if key in seen:
            raise ValueError(f"duplicate ZIP member path: {info.filename}")
        seen.add(key)

        mode = (info.external_attr >> 16) & 0xFFFF
        kind = stat.S_IFMT(mode)
        if kind == stat.S_IFLNK:
            raise ValueError(f"ZIP symlink is forbidden: {info.filename}")
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ValueError(f"special ZIP file type is forbidden: {info.filename}")
        if info.is_dir() != is_directory:
            raise ValueError(f"inconsistent ZIP directory marker: {info.filename}")
        if info.flag_bits & (0x1 | 0x40):
            raise ValueError(f"encrypted ZIP entries are not supported: {info.filename}")
        top_level.add(path.parts[0])
        if path.name == "manifest.json" and not is_directory:
            manifest_roots.add("/".join(path.parts[:-1]))
        prepared.append((info, path, is_directory))

    if len(manifest_roots) != 1:
        raise ValueError("archive must contain exactly one manifest.json at the UCP root")
    prefix = next(iter(manifest_roots))
    # Flat ZIP (manifest.json in archive root) or one top-level session folder.
    if prefix:
        prefix_parts = PurePosixPath(prefix).parts
        if len(prefix_parts) != 1 or len(top_level) != 1 or next(iter(top_level)) != prefix_parts[0]:
            raise ValueError("all ZIP members must be contained in the single UCP root folder")
    # An empty prefix is a valid flat UCP archive (manifest.json plus its
    # sibling folders). A non-empty prefix is the Android-exported folder form.
    prefix_path = PurePosixPath(prefix) if prefix else PurePosixPath()
    result: list[tuple[zipfile.ZipInfo, PurePosixPath, bool]] = []
    for info, path, is_directory in prepared:
        try:
            relative = path.relative_to(prefix_path) if prefix else path
        except ValueError as exc:
            raise ValueError(f"ZIP member is outside UCP root: {info.filename}") from exc
        if not relative.parts:
            if is_directory:
                continue
            raise ValueError(f"invalid UCP root entry: {info.filename}")
        result.append((info, relative, is_directory))
    return prefix, result


def import_session_zip(
    archive_path: Path,
    destination: Path,
    *,
    max_entries: int = 100_000,
    max_uncompressed_bytes: int = 50 * 1024**3,
) -> UcpArchiveImportResult:
    """Extract and validate one UCP archive, then atomically publish it.

    The archive is never extracted directly into the destination. Unsafe paths,
    symlinks, duplicate names, encrypted members, excessive sizes and invalid
    UCP content are rejected. Incomplete/recovered UCP sessions are allowed if
    their structure and recorded integrity data are internally consistent.
    """
    raw_source = archive_path.expanduser().absolute()
    if raw_source.is_symlink():
        raise ValueError("archive_path must not be a symbolic link")
    source = raw_source.resolve(strict=True)
    if not source.is_file():
        raise ValueError("archive_path must reference a regular file")
    target = destination.expanduser().absolute()
    if target.exists():
        raise FileExistsError(f"refusing to overwrite existing destination: {target}")
    if max_entries < 1 or max_uncompressed_bytes < 1:
        raise ValueError("archive limits must be positive")
    target.parent.mkdir(parents=True, exist_ok=True)

    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.staging-", dir=target.parent))
    files_extracted = 0
    try:
        with zipfile.ZipFile(source, "r") as archive:
            infos = archive.infolist()
            if not infos:
                raise ValueError("UCP archive is empty")
            if len(infos) > max_entries:
                raise ValueError(f"ZIP contains {len(infos)} entries; limit is {max_entries}")
            total_size = sum(info.file_size for info in infos)
            if total_size > max_uncompressed_bytes:
                raise ValueError(
                    f"ZIP uncompressed size {total_size} exceeds limit {max_uncompressed_bytes}"
                )
            _, members = _archive_layout(infos)
            for info, relative, is_directory in members:
                output = staging.joinpath(*relative.parts)
                # Parent creation is safe because every component has already
                # been validated and no archive member can create a symlink.
                if is_directory:
                    output.mkdir(parents=True, exist_ok=True)
                    continue
                output.parent.mkdir(parents=True, exist_ok=True)
                if output.exists():
                    raise ValueError(f"ZIP file/directory collision: {relative.as_posix()}")
                written = 0
                with archive.open(info, "r") as input_stream, output.open("xb") as output_stream:
                    while True:
                        chunk = input_stream.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > info.file_size:
                            raise ValueError(f"ZIP member expanded beyond declared size: {info.filename}")
                        output_stream.write(chunk)
                    output_stream.flush()
                    os.fsync(output_stream.fileno())
                if written != info.file_size:
                    raise ValueError(f"ZIP member size mismatch: {info.filename}")
                files_extracted += 1

        manifest_path = staging / "manifest.json"
        if not manifest_path.is_file() or manifest_path.is_symlink():
            raise ValueError("extracted archive does not contain a regular manifest.json")
        with manifest_path.open("r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        if not isinstance(manifest, dict) or not isinstance(manifest.get("session"), dict):
            raise ValueError("manifest.json does not contain a valid UCP session object")

        validation = validate_session(staging)
        if not validation.valid:
            details = "; ".join(
                f"{item.code}: {item.message}" for item in validation.errors[:8]
            )
            raise ValueError(f"UCP archive validation failed: {details}")

        # Same-volume rename publishes the directory only after all validation
        # has passed. os.replace is avoided so an existing destination cannot
        # be silently overwritten in a race.
        try:
            os.rename(staging, target)
        except FileExistsError:
            raise FileExistsError(f"destination appeared during import: {target}")

        validation.session_root = str(target)
        return UcpArchiveImportResult(
            archive_path=str(source),
            destination=str(target),
            session_id=str(manifest["session"].get("session_id", target.name)),
            ucp_version=str(manifest.get("ucp_version", manifest.get("schema_version", "unknown"))),
            session_status=str(manifest["session"].get("status", "unknown")),
            files_extracted=files_extracted,
            validation=validation,
        )
    except (zipfile.BadZipFile, RuntimeError, EOFError) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise ValueError(f"invalid or unsupported ZIP content: {exc}") from exc
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
