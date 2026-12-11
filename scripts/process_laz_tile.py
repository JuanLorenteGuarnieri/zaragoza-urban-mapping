#!/usr/bin/env python3
"""Inspect and optionally decode a real PNOA LAS/LAZ tile into derived assets."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.las_header import inspect_las_header, write_inspection_json  # noqa: E402
from urban_mapping.pnoa_laz_analysis import (  # noqa: E402
    inspect_pnoa_tile,
    sha256_file,
    process_laz_tile,
    write_tile_footprint_geojson,
    write_tile_overview_png,
    write_subtile_grid_geojson,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    inspect = sub.add_parser(
        "inspect",
        help="audit header/VLR metadata, calculate tile extent and write GeoJSON footprint",
    )
    inspect.add_argument("source", type=Path)
    inspect.add_argument("output_dir", type=Path)
    inspect.add_argument("--no-hash", action="store_true", help="skip full-file SHA-256 calculation")
    inspect.add_argument("--no-png", action="store_true", help="skip the tile-extent diagram")

    decode = sub.add_parser(
        "decode",
        help="decode in chunks and create class stats, density raster, ground raster and PLY sample",
    )
    decode.add_argument("source", type=Path)
    decode.add_argument("output_dir", type=Path)
    decode.add_argument("--chunk-size", type=int, default=500_000)
    decode.add_argument("--preview-points", type=int, default=250_000)
    decode.add_argument("--density-resolution", type=float, default=10.0)
    decode.add_argument("--ground-resolution", type=float, default=0.5)
    decode.add_argument("--ground-class", type=int, default=2)
    decode.add_argument("--max-grid-cells", type=int, default=10_000_000)

    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            output = args.output_dir.expanduser().absolute()
            output.mkdir(parents=True, exist_ok=True)
            existing = [
                name for name in (
                    "source_report.json", "las_header_report.json", "tile_footprint.geojson",
                    "tile_extent.png", "subtiles_100m.geojson", "checksums.sha256",
                ) if (output / name).exists()
            ]
            if existing:
                raise FileExistsError("refusing to overwrite: " + ", ".join(existing))
            report = inspect_pnoa_tile(
                args.source, calculate_hash=not args.no_hash, include_vlr_text=True
            )
            header = inspect_las_header(args.source, include_vlr_text=True)
            (output / "source_report.json").write_text(
                json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            write_inspection_json(output / "las_header_report.json", header)
            write_tile_footprint_geojson(report, output / "tile_footprint.geojson")
            subtile_count = write_subtile_grid_geojson(
                report, output / "subtiles_100m.geojson", tile_size_m=100.0
            )
            png_written = False if args.no_png else write_tile_overview_png(
                report, output / "tile_extent.png"
            )
            audit_products = [
                output / "source_report.json", output / "las_header_report.json",
                output / "tile_footprint.geojson", output / "subtiles_100m.geojson",
            ]
            if png_written:
                audit_products.append(output / "tile_extent.png")
            (output / "checksums.sha256").write_text(
                "".join(f"{sha256_file(path)}  {path.name}\n" for path in audit_products),
                encoding="utf-8",
            )
            result = {
                "status": "header_audited_only",
                "output_dir": str(output),
                "asset_id": report["asset_id"],
                "point_count": report["file"]["point_count"],
                "horizontal_epsg": report["spatial_reference"]["horizontal"].get("epsg"),
                "mean_density_points_m2": report["density"][
                    "mean_from_header_point_count_over_header_xy_extent_points_m2"
                ],
                "point_records_decoded": False,
                "extent_png_written": png_written,
                "management_subtiles_100m": subtile_count,
            }
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0

        result = process_laz_tile(
            args.source, args.output_dir,
            chunk_size=args.chunk_size,
            preview_points=args.preview_points,
            density_resolution_m=args.density_resolution,
            ground_resolution_m=args.ground_resolution,
            ground_class=args.ground_class,
            max_grid_cells=args.max_grid_cells,
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
