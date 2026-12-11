"""Dependency-free inspection of the public LAS/LAZ header and VLR directory.

This module deliberately does not decode point records. It can inspect the
uncompressed LAS header at the start of both LAS and LAZ files, but it does not
claim to validate LAZ chunks or interpret CRS/vertical-datum semantics.
"""
from __future__ import annotations

import json
import math
import os
import struct
import tempfile
from pathlib import Path
from typing import Any

_BASE_HEADER_SIZE = 227
_LAS14_HEADER_SIZE = 375
_VLR_HEADER_SIZE = 54
_MAX_VLRS = 100_000


class LasHeaderError(ValueError):
    """Raised when a LAS/LAZ public header or its VLR directory is invalid."""


def _ascii(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("ascii", errors="replace").strip()


def _read_exact(handle, size: int, what: str) -> bytes:
    payload = handle.read(size)
    if len(payload) != size:
        raise LasHeaderError(f"truncated {what}: expected {size} bytes, got {len(payload)}")
    return payload


def inspect_las_header(path: Path, *, include_vlr_text: bool = False) -> dict[str, Any]:
    """Inspect LAS/LAZ fixed header and VLR metadata without reading point data."""
    source = path.expanduser().resolve(strict=True)
    if not source.is_file():
        raise LasHeaderError(f"not a regular file: {source}")

    file_size = source.stat().st_size
    if file_size < _BASE_HEADER_SIZE:
        raise LasHeaderError(f"file is too small to contain a LAS header ({file_size} bytes)")

    with source.open("rb") as handle:
        base = _read_exact(handle, _BASE_HEADER_SIZE, "LAS public header")
        if base[:4] != b"LASF":
            raise LasHeaderError("invalid LAS signature: expected 'LASF'")

        file_source_id, global_encoding = struct.unpack_from("<HH", base, 4)
        version_major, version_minor = base[24], base[25]
        system_identifier = _ascii(base[26:58])
        generating_software = _ascii(base[58:90])
        creation_day, creation_year = struct.unpack_from("<HH", base, 90)
        header_size = struct.unpack_from("<H", base, 94)[0]
        point_data_offset = struct.unpack_from("<I", base, 96)[0]
        number_of_vlrs = struct.unpack_from("<I", base, 100)[0]
        raw_point_format = base[104]
        point_format = raw_point_format & 0x3F
        compressed = bool(raw_point_format & 0x80)
        point_record_length = struct.unpack_from("<H", base, 105)[0]
        legacy_point_count = struct.unpack_from("<I", base, 107)[0]
        scales = struct.unpack_from("<3d", base, 131)
        offsets = struct.unpack_from("<3d", base, 155)
        max_x, min_x, max_y, min_y, max_z, min_z = struct.unpack_from("<6d", base, 179)

        if version_major != 1 or version_minor > 4:
            raise LasHeaderError(f"unsupported LAS version {version_major}.{version_minor}")
        if header_size < _BASE_HEADER_SIZE:
            raise LasHeaderError(f"invalid header size {header_size}; minimum is {_BASE_HEADER_SIZE}")
        if header_size > point_data_offset:
            raise LasHeaderError("header size exceeds point-data offset")
        if point_data_offset > file_size:
            raise LasHeaderError("point-data offset lies beyond end of file")
        if number_of_vlrs > _MAX_VLRS:
            raise LasHeaderError(f"unreasonable VLR count: {number_of_vlrs}")
        if any(not math.isfinite(value) or value <= 0 for value in scales):
            raise LasHeaderError("coordinate scales must be finite and positive")
        if any(not math.isfinite(value) for value in offsets):
            raise LasHeaderError("coordinate offsets must be finite")
        bounds_values = (min_x, max_x, min_y, max_y, min_z, max_z)
        if any(not math.isfinite(value) for value in bounds_values):
            raise LasHeaderError("coordinate bounds contain non-finite values")
        if min_x > max_x or min_y > max_y or min_z > max_z:
            raise LasHeaderError("coordinate minimum exceeds maximum")
        version = (version_major, version_minor)
        maximum_format = 0 if version < (1, 2) else 3 if version < (1, 3) else 5 if version < (1, 4) else 10
        minimum_record_lengths = (20, 28, 26, 34, 57, 63, 30, 36, 38, 59, 67)
        if point_format > maximum_format:
            raise LasHeaderError(f"point format {point_format} is not valid for LAS {version_major}.{version_minor}")
        if point_record_length < minimum_record_lengths[point_format]:
            raise LasHeaderError(
                f"point record length {point_record_length} is below the minimum "
                f"{minimum_record_lengths[point_format]} for format {point_format}"
            )

        extended_point_count: int | None = None
        extended_points_by_return: tuple[int, ...] | None = None
        start_of_first_evlr: int | None = None
        number_of_evlrs: int | None = None
        if (version_major, version_minor) >= (1, 4):
            if header_size < _LAS14_HEADER_SIZE:
                raise LasHeaderError("LAS 1.4 header is shorter than 375 bytes")
            # LAS 1.4 EVLR directory pointers and extended point count.
            handle.seek(235)
            start_of_first_evlr, number_of_evlrs = struct.unpack(
                "<QI", _read_exact(handle, 12, "LAS 1.4 EVLR directory fields")
            )
            if number_of_evlrs > _MAX_VLRS:
                raise LasHeaderError(f"unreasonable EVLR count: {number_of_evlrs}")
            if number_of_evlrs and (start_of_first_evlr < point_data_offset or start_of_first_evlr >= file_size):
                raise LasHeaderError("LAS 1.4 EVLR directory start is outside the valid file range")
            handle.seek(247)
            extended_point_count = struct.unpack("<Q", _read_exact(handle, 8, "LAS 1.4 extended point count"))[0]
            handle.seek(255)
            extended_points_by_return = struct.unpack(
                "<15Q", _read_exact(handle, 15 * 8, "LAS 1.4 extended points-by-return counts")
            )
        point_count = extended_point_count if extended_point_count not in (None, 0) else legacy_point_count
        if not compressed and point_data_offset + point_count * point_record_length > file_size:
            raise LasHeaderError("uncompressed point records extend beyond end of file")

        vlrs: list[dict[str, Any]] = []
        crs_records: list[dict[str, Any]] = []
        handle.seek(header_size)
        vlr_cursor = header_size
        for index in range(number_of_vlrs):
            if vlr_cursor + _VLR_HEADER_SIZE > point_data_offset:
                raise LasHeaderError(f"VLR {index} header extends beyond point-data offset")
            vlr_header = _read_exact(handle, _VLR_HEADER_SIZE, f"VLR {index} header")
            reserved, user_id_raw, record_id, record_length = struct.unpack_from("<H16sHH", vlr_header, 0)
            description = _ascii(vlr_header[22:54])
            user_id = _ascii(user_id_raw)
            vlr_cursor += _VLR_HEADER_SIZE
            if vlr_cursor + record_length > point_data_offset:
                raise LasHeaderError(f"VLR {index} payload extends beyond point-data offset")
            payload = _read_exact(handle, record_length, f"VLR {index} payload")
            vlr_cursor += record_length
            entry: dict[str, Any] = {
                "index": index,
                "reserved": reserved,
                "user_id": user_id,
                "record_id": record_id,
                "record_length": record_length,
                "description": description,
            }
            vlrs.append(entry)
            if user_id.lower() == "lasf_projection":
                crs_entry = dict(entry)
                if record_id in (2111, 2112):
                    # LAS 1.4: 2111 is OGC Math Transform WKT; 2112 is
                    # the actual OGC Coordinate System WKT.
                    crs_entry["record_type"] = "WKT_math_transform" if record_id == 2111 else "WKT"
                    text_payload = payload.rstrip(b"\0").decode("utf-8", errors="replace")
                    crs_entry["text_preview"] = text_payload[:2048] if include_vlr_text else None
                    crs_entry["contains_wkt_text"] = bool(text_payload.strip())
                elif record_id == 34735:
                    crs_entry["record_type"] = "GeoKeyDirectoryTag"
                    crs_entry["contains_geotiff_crs_keys"] = len(payload) >= 8
                elif record_id == 34736:
                    crs_entry["record_type"] = "GeoDoubleParamsTag"
                elif record_id == 34737:
                    crs_entry["record_type"] = "GeoAsciiParamsTag"
                crs_records.append(crs_entry)

    warnings: list[str] = []
    if not crs_records:
        warnings.append("No recognized CRS-related VLR found; inspect EVLRs or external product metadata.")
    if version_minor < 4 and extended_point_count is None:
        count_source = "legacy_header"
    else:
        count_source = "extended_header" if extended_point_count not in (None, 0) else "legacy_fallback"
    if compressed and source.suffix.lower() != ".laz":
        warnings.append("Point-format compression bit is set but file extension is not .laz.")
    if not compressed and source.suffix.lower() == ".laz":
        warnings.append("File extension is .laz but the point-format compression bit is not set.")
    if point_count == 0:
        warnings.append("Point count is zero; verify whether this is an empty or malformed source.")
    if extended_points_by_return is not None:
        return_count_total = sum(extended_points_by_return)
        if return_count_total not in (0, point_count):
            warnings.append(
                "The sum of LAS 1.4 points-by-return counters differs from the declared point count."
            )

    return {
        "file": str(source),
        "file_size_bytes": file_size,
        "signature": "LASF",
        "version": f"{version_major}.{version_minor}",
        "file_source_id": file_source_id,
        "global_encoding": global_encoding,
        "system_identifier": system_identifier,
        "generating_software": generating_software,
        "creation_day_of_year": creation_day or None,
        "creation_year": creation_year or None,
        "header_size_bytes": header_size,
        "point_data_offset_bytes": point_data_offset,
        "number_of_vlrs": number_of_vlrs,
        "point_format_id": point_format,
        "point_data_compressed_flag": compressed,
        "point_record_length_bytes": point_record_length,
        "point_count": point_count,
        "point_count_source": count_source,
        "points_by_return": (
            {str(index + 1): count for index, count in enumerate(extended_points_by_return) if count}
            if extended_points_by_return is not None else None
        ),
        "start_of_first_evlr_bytes": start_of_first_evlr,
        "number_of_evlrs": number_of_evlrs,
        "coordinate_scales": {axis: value for axis, value in zip("xyz", scales)},
        "coordinate_offsets": {axis: value for axis, value in zip("xyz", offsets)},
        "bounds": {
            "min": {axis: value for axis, value in zip("xyz", (min_x, min_y, min_z))},
            "max": {axis: value for axis, value in zip("xyz", (max_x, max_y, max_z))},
        },
        "vlrs": vlrs,
        "crs_related_vlrs": crs_records,
        "crs_interpretation": "not_performed",
        "vertical_datum": "unknown",
        "evlr_directory_inspected": False,
        "point_records_decoded": False,
        "warnings": warnings,
    }


def write_inspection_json(path: Path, payload: dict[str, Any]) -> None:
    """Write an inspection result atomically as UTF-8 JSON."""
    destination = path.expanduser().absolute()
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, destination)
    except Exception:
        Path(temporary_name).unlink(missing_ok=True)
        raise
