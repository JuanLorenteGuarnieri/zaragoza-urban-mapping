"""Chunked analysis and preview generation for real PNOA LAS/LAZ tiles.

The input LAS/LAZ file is always treated as immutable. Header-only inspection
works without a point decoder; full products require laspy plus a LAZ backend.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterator

from .las_header import inspect_las_header, write_inspection_json


CLASS_NAMES: dict[int, str] = {
    0: "Never classified",
    1: "Unclassified",
    2: "Ground",
    3: "Low vegetation",
    4: "Medium vegetation",
    5: "High vegetation",
    6: "Building",
    7: "Low point / noise",
    8: "Model key-point",
    9: "Water",
    10: "Rail",
    11: "Road surface",
    12: "Overlap points",
    13: "Wire guard",
    14: "Wire conductor",
    15: "Transmission tower",
    16: "Wire-structure connector",
    17: "Bridge deck",
    18: "High noise",
}

PNOA_CLASSIFICATION_EXPECTED = {
    1: "Unclassified",
    2: "Ground",
    3: "Low vegetation",
    4: "Medium vegetation",
    5: "High vegetation",
    6: "Building",
    7: "Low point / noise",
    12: "Overlap points",
    17: "Bridge deck (NPC02 basic-editing addition)",
}


class LazProcessingError(RuntimeError):
    """Raised when a LAS/LAZ tile cannot be processed safely."""


def sha256_file(path: Path, chunk_bytes: int = 1024 * 1024) -> str:
    """Return a streaming SHA-256 digest without loading the complete file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_bytes), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_wkt(header: dict[str, Any]) -> str | None:
    for record in header.get("crs_related_vlrs", []):
        if record.get("record_id") == 2112 and record.get("text_preview"):
            return str(record["text_preview"])
    return None


def _interpret_horizontal_crs(header: dict[str, Any]) -> dict[str, Any]:
    wkt = _extract_wkt(header)
    if not wkt:
        return {
            "status": "missing_wkt_vlr",
            "epsg": None,
            "name": None,
            "is_compound": None,
            "axis_count": None,
        }
    try:
        from pyproj import CRS
        crs = CRS.from_wkt(wkt)
        return {
            "status": "parsed_from_lasf_projection_2112",
            "epsg": crs.to_epsg(),
            "name": crs.name,
            "is_compound": bool(crs.is_compound),
            "axis_count": len(crs.axis_info),
            "axis_names": [axis.name for axis in crs.axis_info],
            "axis_units": [axis.unit_name for axis in crs.axis_info],
        }
    except ImportError:
        match = re.search(r'ID\["EPSG"\s*,\s*(\d+)\]\s*\]\s*$', wkt)
        return {
            "status": "wkt_present_pyproj_unavailable",
            "epsg": int(match.group(1)) if match else None,
            "name": None,
            "is_compound": None,
            "axis_count": None,
        }
    except Exception as exc:
        return {
            "status": "wkt_parse_failed",
            "epsg": None,
            "name": None,
            "is_compound": None,
            "axis_count": None,
            "error": str(exc),
        }


def _parse_pnoa_filename(path: Path) -> dict[str, Any]:
    pattern = re.compile(
        r"^PNOA_(?P<year>\d{4})_(?P<region>[A-Z]{3})_"
        r"(?P<x>\d{3})-(?P<y>\d{4})_H(?P<zone>\d{2})_(?P<product>NPC\d{2})\.laz$",
        re.IGNORECASE,
    )
    match = pattern.match(path.name)
    if not match:
        return {"recognized": False, "source_filename": path.name}
    values = match.groupdict()
    return {
        "recognized": True,
        "survey_year_from_filename": int(values["year"]),
        "region_code": values["region"].upper(),
        "tile_x_km_index": int(values["x"]),
        "tile_y_km_index": int(values["y"]),
        "utm_zone": int(values["zone"]),
        "classification_product": values["product"].upper(),
        "source_filename": path.name,
    }


def _creation_date(header: dict[str, Any]) -> str | None:
    year = header.get("creation_year")
    day = header.get("creation_day_of_year")
    if not year or not day:
        return None
    try:
        return (date(int(year), 1, 1) + timedelta(days=int(day) - 1)).isoformat()
    except (ValueError, OverflowError):
        return None


def inspect_pnoa_tile(source: Path, *, include_vlr_text: bool = True,
                      calculate_hash: bool = True) -> dict[str, Any]:
    """Build a reproducible source audit from the public header and file bytes."""
    candidate = source.expanduser().absolute()
    if candidate.is_symlink():
        raise LazProcessingError("source must not be a symbolic link")
    source = candidate.resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in {".las", ".laz"}:
        raise LazProcessingError("source must be a regular .las or .laz file")

    header = inspect_las_header(source, include_vlr_text=include_vlr_text)
    bounds = header["bounds"]
    xmin, ymin, zmin = (float(bounds["min"][axis]) for axis in "xyz")
    xmax, ymax, zmax = (float(bounds["max"][axis]) for axis in "xyz")
    width, height = xmax - xmin, ymax - ymin
    area = width * height
    mean_density = header["point_count"] / area if area > 0 else None
    horizontal = _interpret_horizontal_crs(header)
    if horizontal.get("epsg") == 25830:
        try:
            from pyproj import Transformer
            transformer = Transformer.from_crs("EPSG:25830", "EPSG:4326", always_xy=True)
            corners = [
                transformer.transform(xmin, ymin),
                transformer.transform(xmax, ymin),
                transformer.transform(xmax, ymax),
                transformer.transform(xmin, ymax),
                transformer.transform(xmin, ymin),
            ]
            centre = transformer.transform((xmin + xmax) / 2, (ymin + ymax) / 2)
            geographic = {
                "crs": "OGC:CRS84",
                "polygon_lon_lat": [[float(lon), float(lat)] for lon, lat in corners],
                "centroid_lon_lat": [float(centre[0]), float(centre[1])],
            }
        except ImportError:
            geographic = {"status": "pyproj_unavailable"}
    else:
        geographic = {"status": "not_transformed_without_confirmed_epsg_25830"}

    filename_info = _parse_pnoa_filename(source)
    returns = header.get("points_by_return") or {}
    return_total = sum(int(value) for value in returns.values())
    return_summary = {
        str(number): {
            "count": int(count),
            "percentage": (float(count) / header["point_count"] * 100.0)
            if header["point_count"] else 0.0,
        }
        for number, count in sorted(returns.items(), key=lambda item: int(item[0]))
    }

    return {
        "schema_version": "1.0.0",
        "asset_id": (
            f"pnoa:{filename_info.get('survey_year_from_filename', 'unknown')}:"
            f"{filename_info.get('tile_x_km_index', 'unknown')}-"
            f"{filename_info.get('tile_y_km_index', 'unknown')}:"
            f"{filename_info.get('product', filename_info.get('classification_product', 'unknown'))}"
        ),
        "source": {
            "filename": source.name,
            "file_size_bytes": source.stat().st_size,
            "sha256": sha256_file(source) if calculate_hash else None,
            "expected_project_path": f"data/third_party/pnoa/{source.name}",
            "source_is_immutable": True,
            "header_inspected": True,
            "point_records_decoded": False,
        },
        "pnoa_filename": filename_info,
        "file": {
            "las_version": header["version"],
            "point_format_id": header["point_format_id"],
            "point_record_length_bytes": header["point_record_length_bytes"],
            "point_data_compressed": header["point_data_compressed_flag"],
            "number_of_vlrs": header["number_of_vlrs"],
            "number_of_evlrs": header["number_of_evlrs"],
            "generating_software": header["generating_software"],
            "system_identifier": header["system_identifier"],
            "header_creation_date": _creation_date(header),
            "point_count": header["point_count"],
            "points_by_return": return_summary,
            "sum_points_by_return": return_total,
            "point_count_source": header["point_count_source"],
            "coordinate_scales": header["coordinate_scales"],
            "coordinate_offsets": header["coordinate_offsets"],
            "z_range_m": [zmin, zmax],
        },
        "spatial_reference": {
            "horizontal": horizontal,
            "vertical": {
                "header_encodes_vertical_crs": bool(horizontal.get("is_compound")),
                "header_vertical_datum": "not_encoded_in_horizontal_WKT",
                "pnoa_third_coverage_specification": "orthometric heights; EGM2008-REDNAP",
                "pnoa_specification_is_external_to_file_header": True,
            },
        },
        "extent": {
            "crs": "EPSG:25830" if horizontal.get("epsg") == 25830 else None,
            "bounds_xy_m": [xmin, ymin, xmax, ymax],
            "bounds_xyz_m": [xmin, ymin, zmin, xmax, ymax, zmax],
            "width_m": width,
            "height_m": height,
            "area_km2": area / 1_000_000.0,
            "geographic": geographic,
        },
        "density": {
            "mean_from_header_point_count_over_header_xy_extent_points_m2": mean_density,
            "pnoa_third_coverage_nominal_minimum_points_m2": 5.0,
            "comparison": (
                "mean_above_nominal_minimum"
                if mean_density is not None and mean_density >= 5.0 else "mean_below_nominal_minimum"
            ),
            "warning": "Tile-wide average only; local density distribution is unknown until point records are decoded.",
        },
        "classification": {
            "product_from_filename": filename_info.get("classification_product"),
            "classification_counts_decoded": False,
            "expected_npc02_core_codes_from_ign_spec": PNOA_CLASSIFICATION_EXPECTED,
        },
        "validation": {
            "header_warnings": header["warnings"],
            "return_count_sum_matches_point_count": (
                return_total == header["point_count"] if returns else None
            ),
            "evlr_directory_inspected": False,
            "laZ_chunk_stream_validated": False,
            "point_coordinates_validated": False,
            "status": "header_audited_only",
        },
        "references": {
            "pnoa_technical_specifications": "https://pnoa.ign.es/pnoa-lidar/especificaciones-tecnicas",
            "pnoa_download_products": "https://pnoa.ign.es/pnoa-lidar/productos-a-descarga",
            "pnoa_third_coverage_status": "https://pnoa.ign.es/web/portal/pnoa-lidar/tercera-cobertura",
            "pnoa_npc_classification_specification": (
                "https://pnoa.ign.es/resources/archivos/EspTec/"
                "Especificaciones_Tecnicas_clasificacion_241004-LID3-SPC-LID-00122-IGN_Ed_2.0_NP.pdf"
            ),
        },
    }


def write_tile_footprint_geojson(report: dict[str, Any], destination: Path) -> None:
    """Write the footprint in RFC 7946 longitude/latitude coordinates."""
    geographic = report["extent"]["geographic"]
    if "polygon_lon_lat" not in geographic:
        raise LazProcessingError("cannot create RFC 7946 footprint without a confirmed CRS transform")
    coords = geographic["polygon_lon_lat"]
    feature = {
        "type": "Feature",
        "properties": {
            "asset_id": report["asset_id"],
            "source_filename": report["source"]["filename"],
            "horizontal_crs": report["extent"]["crs"],
            "point_count_header": report["file"]["point_count"],
            "mean_density_points_m2": report["density"]["mean_from_header_point_count_over_header_xy_extent_points_m2"],
            "classification_product": report["classification"]["product_from_filename"],
            "vertical_reference_note": report["spatial_reference"]["vertical"]["pnoa_third_coverage_specification"],
            "point_records_decoded": False,
        },
        "geometry": {"type": "Polygon", "coordinates": [coords]},
    }
    collection = {
        "type": "FeatureCollection",
        "name": "pnoa_tile_footprint",
        "features": [feature],
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(collection, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_tile_overview_png(report: dict[str, Any], destination: Path) -> bool:
    """Render a clearly labelled tile-extent diagram (not a point-cloud preview)."""
    try:
        import matplotlib.pyplot as plt
        from pyproj import Transformer
    except ImportError:
        return False

    xmin, ymin, xmax, ymax = report["extent"]["bounds_xy_m"]
    fig, ax = plt.subplots(figsize=(8, 8), dpi=150)
    ax.plot(
        [xmin, xmax, xmax, xmin, xmin],
        [ymin, ymin, ymax, ymax, ymin],
        linewidth=2,
    )
    ax.scatter([(xmin + xmax) / 2], [(ymin + ymax) / 2], marker="+", s=100)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(xmin - 50, xmax + 50)
    ax.set_ylim(ymin - 50, ymax + 50)
    ax.set_xlabel("Easting (m), EPSG:25830")
    ax.set_ylabel("Northing (m), EPSG:25830")
    ax.set_title("PNOA tile footprint — header-derived extent\nNo point records decoded")
    ax.grid(True, alpha=0.25)
    info = (
        f"{report['source']['filename']}\n"
        f"{report['file']['point_count']:,} points (header)\n"
        f"{report['density']['mean_from_header_point_count_over_header_xy_extent_points_m2']:.2f} pts/m² mean\n"
        f"Z: {report['file']['z_range_m'][0]:.3f}–{report['file']['z_range_m'][1]:.3f} m"
    )
    ax.text(0.02, 0.02, info, transform=ax.transAxes, ha="left", va="bottom",
            fontsize=8, bbox={"boxstyle": "round", "alpha": 0.9})
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, bbox_inches="tight")
    plt.close(fig)
    return True



def write_subtile_grid_geojson(report: dict[str, Any], destination: Path,
                              *, tile_size_m: float = 100.0) -> int:
    """Create management subtiles inside the source footprint.

    The cells represent a spatial index only. They are not claims that point
    content, buildings, or captured street imagery have been validated inside
    every cell.
    """
    if not math.isfinite(tile_size_m) or tile_size_m <= 0:
        raise ValueError("tile_size_m must be finite and positive")
    if report["extent"]["crs"] != "EPSG:25830":
        raise LazProcessingError("subtile grid requires a confirmed EPSG:25830 source")
    try:
        from pyproj import Transformer
    except ImportError as exc:
        raise LazProcessingError("pyproj is required to export RFC 7946 subtile polygons") from exc

    xmin, ymin, xmax, ymax = report["extent"]["bounds_xy_m"]
    transformer = Transformer.from_crs("EPSG:25830", "EPSG:4326", always_xy=True)
    features = []
    row = 0
    y0 = ymin
    tolerance = 1e-8
    while y0 < ymax - tolerance:
        y1 = min(y0 + tile_size_m, ymax)
        col = 0
        x0 = xmin
        while x0 < xmax - tolerance:
            x1 = min(x0 + tile_size_m, xmax)
            corners_xy = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
            ring = []
            for x, y in corners_xy:
                lon, lat = transformer.transform(x, y)
                ring.append([float(lon), float(lat)])
            tile_id = f"EPSG25830_L{tile_size_m:g}_X{x0:g}_Y{y0:g}"
            features.append({
                "type": "Feature",
                "properties": {
                    "tile_id": tile_id,
                    "parent_asset_id": report["asset_id"],
                    "grid_row_south_to_north": row,
                    "grid_col_west_to_east": col,
                    "bounds_xy_m": [x0, y0, x1, y1],
                    "tile_size_m": tile_size_m,
                    "content_status": "extent_only_not_decoded",
                    "point_count": None,
                    "capture_coverage": "unknown",
                },
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            })
            x0 = x1
            col += 1
        y0 = y1
        row += 1

    collection = {
        "type": "FeatureCollection",
        "name": f"{report['asset_id']}_subtiles_{tile_size_m:g}m",
        "metadata": {
            "coordinate_operation": "EPSG:25830 to OGC:CRS84 via pyproj",
            "source_extent_only": True,
            "source_points_decoded": False,
            "tile_size_m": tile_size_m,
        },
        "features": features,
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(collection, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return len(features)

def _validate_point_bounds(
    x: Any, y: Any, z: Any, bounds_xyz: list[float], scales: dict[str, float], np: Any
) -> None:
    """Reject decoded coordinates outside header bounds beyond LAS quantization."""
    xmin, ymin, zmin, xmax, ymax, zmax = bounds_xyz
    tolerances = {axis: max(float(scales[axis]) * 2.0, 1e-6) for axis in "xyz"}
    checks = (
        ("x", x, xmin, xmax),
        ("y", y, ymin, ymax),
        ("z", z, zmin, zmax),
    )
    for axis, values, lower, upper in checks:
        if values.size and (
            float(np.min(values)) < lower - tolerances[axis]
            or float(np.max(values)) > upper + tolerances[axis]
        ):
            raise LazProcessingError(
                f"decoded {axis.upper()} coordinates exceed LAS header bounds "
                f"[{lower}, {upper}] beyond the {tolerances[axis]} m tolerance"
            )


def _validate_return_histogram(header_returns: dict[str, Any] | None,
                                decoded_counts: Any) -> dict[str, Any]:
    """Compare decoded LAS return numbers with LAS 1.4 extended header counters."""
    if not header_returns:
        return {"available_in_header": False, "matches_header": None, "mismatches": {}}
    mismatches: dict[str, dict[str, int]] = {}
    for return_number in range(1, 16):
        header_value = header_returns.get(str(return_number), 0)
        expected = int(header_value.get("count", 0) if isinstance(header_value, dict) else header_value)
        observed = int(decoded_counts[return_number]) if return_number < len(decoded_counts) else 0
        if expected != observed:
            mismatches[str(return_number)] = {"header": expected, "decoded": observed}
    if mismatches:
        raise LazProcessingError(
            "decoded return-number histogram disagrees with LAS 1.4 header counters: "
            + json.dumps(mismatches, sort_keys=True)
        )
    return {"available_in_header": True, "matches_header": True, "mismatches": {}}


def _density_values(counts: Any, nx: int, ny: int, xmin: float, ymin: float,
                    xmax: float, ymax: float, resolution: float, np: Any) -> Any:
    """Return per-cell points/m², using true area for partial edge cells."""
    x_widths = np.full(nx, resolution, dtype=np.float64)
    y_heights = np.full(ny, resolution, dtype=np.float64)
    x_widths[-1] = xmax - (xmin + (nx - 1) * resolution)
    y_heights[-1] = ymax - (ymin + (ny - 1) * resolution)
    cell_areas = np.outer(y_heights, x_widths)
    if np.any(cell_areas <= 0):
        raise LazProcessingError("computed non-positive raster cell area")
    return counts.reshape((ny, nx)).astype(np.float32) / cell_areas.astype(np.float32)


def _write_binary_ply(path: Path, points: Any) -> None:
    """Write a binary little-endian PLY with double XYZ and 8-bit RGB."""
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(points['x'])}\n"
        "property double x\nproperty double y\nproperty double z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        "end_header\n"
    ).encode("ascii")
    dtype = [
        ("x", "<f8"), ("y", "<f8"), ("z", "<f8"),
        ("red", "u1"), ("green", "u1"), ("blue", "u1"),
    ]
    structured = __import__("numpy").empty(len(points["x"]), dtype=dtype)
    for name in ("x", "y", "z", "red", "green", "blue"):
        structured[name] = points[name]
    with path.open("wb") as handle:
        handle.write(header)
        structured.tofile(handle)


def process_laz_tile(
    source: Path,
    output_dir: Path,
    *,
    chunk_size: int = 500_000,
    preview_points: int = 250_000,
    density_resolution_m: float = 10.0,
    ground_resolution_m: float = 0.5,
    ground_class: int = 2,
    max_grid_cells: int = 10_000_000,
) -> dict[str, Any]:
    """Decode a LAZ tile in chunks and create measured summary/preview rasters.

    The ground raster stores the minimum class-2 Z observed in each cell. It
    does not interpolate gaps, classify new points, or claim to be an official
    PNOA MDT. The preview is a deterministic stream-stride sample, not a
    geometrically uniform voxel sample.
    """
    candidate = source.expanduser().absolute()
    if candidate.is_symlink():
        raise LazProcessingError("source must not be a symbolic link")
    source = candidate.resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in {".las", ".laz"}:
        raise LazProcessingError("source must be a regular .las or .laz file")
    if chunk_size <= 0 or preview_points <= 0:
        raise ValueError("chunk_size and preview_points must be positive")
    if not 0 <= ground_class <= 255:
        raise ValueError("ground_class must be in the range 0..255")
    if max_grid_cells <= 0:
        raise ValueError("max_grid_cells must be positive")
    if not math.isfinite(density_resolution_m) or density_resolution_m <= 0:
        raise ValueError("density_resolution_m must be finite and positive")
    if not math.isfinite(ground_resolution_m) or ground_resolution_m <= 0:
        raise ValueError("ground_resolution_m must be finite and positive")

    try:
        import laspy
        import numpy as np
        import rasterio
        from rasterio.transform import from_origin
    except ImportError as exc:
        raise LazProcessingError(
            "Full LAZ processing requires `pip install -r requirements-lidar.txt` "
            "(laspy[lazrs], numpy, rasterio, pyproj)."
        ) from exc

    report = inspect_pnoa_tile(source, calculate_hash=True)
    if report["extent"]["crs"] != "EPSG:25830":
        raise LazProcessingError("this workflow requires confirmed EPSG:25830 for this PNOA tile")
    xmin, ymin, xmax, ymax = report["extent"]["bounds_xy_m"]
    nx = int(math.ceil((xmax - xmin) / density_resolution_m))
    ny = int(math.ceil((ymax - ymin) / density_resolution_m))
    gx = int(math.ceil((xmax - xmin) / ground_resolution_m))
    gy = int(math.ceil((ymax - ymin) / ground_resolution_m))
    if nx * ny > max_grid_cells or gx * gy > max_grid_cells:
        raise LazProcessingError(
            f"requested raster grid is too large (density={nx*ny:,}, ground={gx*gy:,} cells)"
        )

    output_dir = output_dir.expanduser().absolute()
    if output_dir.is_symlink():
        raise LazProcessingError("output directory must not be a symbolic link")
    if output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir())):
        raise FileExistsError(f"refusing to overwrite non-empty output directory: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.incomplete-", dir=output_dir.parent))
    bounds_xyz = [xmin, ymin, report["file"]["z_range_m"][0],
                  xmax, ymax, report["file"]["z_range_m"][1]]
    scales = report["file"]["coordinate_scales"]

    try:
        density_counts = np.zeros(nx * ny, dtype=np.uint64)
        ground_min = np.full(gx * gy, np.inf, dtype=np.float32)
        class_counts = np.zeros(256, dtype=np.uint64)
        class_z_min = np.full(256, np.inf, dtype=np.float64)
        class_z_max = np.full(256, -np.inf, dtype=np.float64)
        return_counts = np.zeros(16, dtype=np.uint64)
        total_seen = 0
        sample_stride = max(1, int(math.ceil(report["file"]["point_count"] / preview_points)))
        sample_offset = (report["file"]["point_count"] * 2654435761) % sample_stride
        sample_batches: list[Any] = []
        has_rgb: bool | None = None

        try:
            reader_context = laspy.open(str(source))
            with reader_context as reader:
                for chunk in reader.chunk_iterator(chunk_size):
                    x = np.asarray(chunk.x, dtype=np.float64)
                    y = np.asarray(chunk.y, dtype=np.float64)
                    z = np.asarray(chunk.z, dtype=np.float64)
                    classification = np.asarray(chunk.classification, dtype=np.uint8)
                    returns = np.asarray(chunk.return_number, dtype=np.uint8)
                    n = len(x)
                    if n == 0:
                        continue
                    _validate_point_bounds(x, y, z, bounds_xyz, scales, np)
                    total_seen += n
                    class_counts += np.bincount(classification, minlength=256).astype(np.uint64)
                    return_counts += np.bincount(returns, minlength=16).astype(np.uint64)

                    for code in np.unique(classification):
                        mask = classification == code
                        class_z_min[int(code)] = min(class_z_min[int(code)], float(np.min(z[mask])))
                        class_z_max[int(code)] = max(class_z_max[int(code)], float(np.max(z[mask])))

                    valid = (
                        np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
                        & (x >= xmin) & (x <= xmax) & (y >= ymin) & (y <= ymax)
                    )
                    if np.any(valid):
                        xidx = np.floor((x[valid] - xmin) / density_resolution_m).astype(np.int64)
                        yidx = np.floor((ymax - y[valid]) / density_resolution_m).astype(np.int64)
                        xidx = np.clip(xidx, 0, nx - 1)
                        yidx = np.clip(yidx, 0, ny - 1)
                        flat = yidx * nx + xidx
                        density_counts += np.bincount(flat, minlength=nx * ny).astype(np.uint64)

                    ground_mask = valid & (classification == ground_class)
                    if np.any(ground_mask):
                        xg = np.floor((x[ground_mask] - xmin) / ground_resolution_m).astype(np.int64)
                        yg = np.floor((ymax - y[ground_mask]) / ground_resolution_m).astype(np.int64)
                        xg = np.clip(xg, 0, gx - 1)
                        yg = np.clip(yg, 0, gy - 1)
                        np.minimum.at(ground_min, yg * gx + xg, z[ground_mask].astype(np.float32))

                    global_indices = np.arange(total_seen - n, total_seen, dtype=np.int64)
                    sample_mask = (global_indices % sample_stride) == sample_offset
                    if np.any(sample_mask):
                        sample_indices = np.flatnonzero(sample_mask)
                        if has_rgb is None:
                            dimensions = set(chunk.point_format.dimension_names)
                            has_rgb = {"red", "green", "blue"}.issubset(dimensions)
                        if has_rgb:
                            rgb16 = np.column_stack([
                                np.asarray(chunk.red[sample_indices], dtype=np.uint32),
                                np.asarray(chunk.green[sample_indices], dtype=np.uint32),
                                np.asarray(chunk.blue[sample_indices], dtype=np.uint32),
                            ])
                            if int(rgb16.max(initial=0)) <= 255:
                                rgb8 = rgb16.astype(np.uint8)
                            else:
                                rgb8 = (rgb16 >> 8).astype(np.uint8)
                        else:
                            intensity = np.asarray(chunk.intensity[sample_indices], dtype=np.uint32)
                            rgb8 = np.repeat((intensity >> 8).astype(np.uint8)[:, None], 3, axis=1)
                        sample_batches.append({
                            "x": x[sample_indices], "y": y[sample_indices], "z": z[sample_indices],
                            "red": rgb8[:, 0], "green": rgb8[:, 1], "blue": rgb8[:, 2],
                        })
        except Exception as exc:
            raise LazProcessingError(f"failed while decoding LAS/LAZ point stream: {exc}") from exc

        if total_seen != report["file"]["point_count"]:
            raise LazProcessingError(
                f"decoded {total_seen:,} points but header declares {report['file']['point_count']:,}"
            )
        if int(class_counts.sum()) != total_seen:
            raise LazProcessingError("classification histogram does not sum to decoded point count")
        if int(return_counts.sum()) != total_seen:
            raise LazProcessingError("return-number histogram does not sum to decoded point count")
        return_header_validation = _validate_return_histogram(
            report["file"].get("points_by_return"), return_counts
        )
        if total_seen == 0:
            raise LazProcessingError("the source contains no decoded points")

        sample = {
            key: np.concatenate([batch[key] for batch in sample_batches]) if sample_batches
            else np.asarray([], dtype=np.float64)
            for key in ("x", "y", "z", "red", "green", "blue")
        }
        sample_points = min(len(sample["x"]), preview_points)
        sample = {key: value[:sample_points] for key, value in sample.items()}
        _write_binary_ply(staging_dir / "preview_sample.ply", sample)

        with (staging_dir / "classification_counts.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["class_code", "class_name", "point_count", "percentage", "min_z_m", "max_z_m"])
            for code, count in enumerate(class_counts):
                if count:
                    writer.writerow([
                        code, CLASS_NAMES.get(code, "Other / user-defined"),
                        int(count), float(count) / total_seen * 100.0,
                        float(class_z_min[code]), float(class_z_max[code]),
                    ])
        with (staging_dir / "return_counts.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["return_number", "point_count", "percentage"])
            for code, count in enumerate(return_counts):
                if count:
                    writer.writerow([code, int(count), float(count) / total_seen * 100.0])

        density_array = _density_values(
            density_counts, nx, ny, xmin, ymin, xmax, ymax, density_resolution_m, np
        )
        density_path = staging_dir / "density.tif"
        with rasterio.open(
            density_path, "w", driver="GTiff", width=nx, height=ny, count=1,
            dtype="float32", crs="EPSG:25830",
            transform=from_origin(xmin, ymax, density_resolution_m, density_resolution_m),
            nodata=None, compress="deflate",
        ) as dst:
            dst.write(density_array, 1)
            dst.set_band_description(1, "Point density (points per square metre)")
            dst.update_tags(
                source=source.name, algorithm="chunked point counting",
                cell_size_m=str(density_resolution_m),
                note="Derived from decoded point records; not the PNOA flight density QA report.",
            )

        ground_grid = ground_min.reshape((gy, gx))
        ground_grid[~np.isfinite(ground_grid)] = -9999.0
        ground_path = staging_dir / "ground_min_raw.tif"
        with rasterio.open(
            ground_path, "w", driver="GTiff", width=gx, height=gy, count=1,
            dtype="float32", crs="EPSG:25830",
            transform=from_origin(xmin, ymax, ground_resolution_m, ground_resolution_m),
            nodata=-9999.0, compress="deflate",
        ) as dst:
            dst.write(ground_grid, 1)
            dst.set_band_description(1, f"Minimum observed Z for LAS classification {ground_class}")
            dst.update_tags(
                source=source.name, classification_code=str(ground_class),
                algorithm="minimum Z per cell; no interpolation or gap filling",
                cell_size_m=str(ground_resolution_m),
                vertical_reference="orthometric EGM2008-REDNAP per PNOA third-coverage specification",
                note="Experimental raw rasterization; not an official PNOA MDT.",
            )

        nonzero_classes = {
            str(code): {
                "name": CLASS_NAMES.get(code, "Other / user-defined"),
                "count": int(count),
                "percentage": float(count) / total_seen * 100.0,
                "min_z_m": float(class_z_min[code]),
                "max_z_m": float(class_z_max[code]),
            }
            for code, count in enumerate(class_counts) if count
        }
        result = {
            "schema_version": "1.0.0",
            "status": "decoded_and_products_written",
            "source": {**report["source"], "point_records_decoded": True},
            "decoded_point_count": total_seen,
            "class_counts": nonzero_classes,
            "return_counts": {
                str(code): int(count) for code, count in enumerate(return_counts) if count
            },
            "preview": {
                "path": "preview_sample.ply",
                "point_count": sample_points,
                "selection": "deterministic stream-stride sample",
                "has_source_rgb": bool(has_rgb),
            },
            "density_raster": {
                "path": "density.tif",
                "resolution_m": density_resolution_m,
                "definition": "count of all decoded points divided by cell area",
            },
            "ground_raster": {
                "path": "ground_min_raw.tif",
                "resolution_m": ground_resolution_m,
                "classification_code": ground_class,
                "definition": "minimum observed Z of ground-class points per cell; no interpolation",
                "is_official_mdt": False,
            },
            "products": {},
            "validation": {
                "decoded_count_matches_header": total_seen == report["file"]["point_count"],
                "class_histogram_matches_decoded_count": int(class_counts.sum()) == total_seen,
                "return_histogram_matches_decoded_count": int(return_counts.sum()) == total_seen,
                "return_histogram_matches_las14_header": return_header_validation["matches_header"],
                "return_histogram_mismatches": return_header_validation["mismatches"],
                "decoded_coordinates_within_header_bounds": True,
                "source_modified": False,
            },
        }
        product_names = [
            "classification_counts.csv", "return_counts.csv", "density.tif",
            "ground_min_raw.tif", "preview_sample.ply",
        ]
        result["products"] = {
            name: {
                "size_bytes": (staging_dir / name).stat().st_size,
                "sha256": sha256_file(staging_dir / name),
            }
            for name in product_names
        }
        (staging_dir / "decoded_analysis.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        if output_dir.exists():
            output_dir.rmdir()  # It was checked to be empty before processing.
        staging_dir.replace(output_dir)
        return result
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)
