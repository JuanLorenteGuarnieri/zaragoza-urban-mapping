#!/usr/bin/env python3
"""Create derived PNOA previews, ground DEMs and XY LAZ tiles using PDAL."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from urban_mapping.pnoa_processing import (  # noqa: E402
    build_ground_dem_pipeline, build_preview_pipeline, build_split_pipeline, run_pdal_pipeline,
)

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    preview = sub.add_parser("preview", help="decimate a LAS/LAZ file to an XYZ PLY")
    preview.add_argument("source", type=Path); preview.add_argument("destination", type=Path)
    preview.add_argument("--voxel-size", type=float, default=0.5)
    preview.add_argument("--target-epsg", type=int); preview.add_argument("--source-srs")
    preview.add_argument("--dry-run", action="store_true"); preview.add_argument("--log", type=Path)
    preview.add_argument("--bounds", type=float, nargs=6, metavar=("XMIN","YMIN","ZMIN","XMAX","YMAX","ZMAX"))
    dem = sub.add_parser("ground-dem", help="rasterize LAS ground class to GeoTIFF")
    dem.add_argument("source", type=Path); dem.add_argument("destination", type=Path)
    dem.add_argument("--resolution", type=float, default=0.5); dem.add_argument("--ground-class", type=int, default=2)
    dem.add_argument("--target-epsg", type=int); dem.add_argument("--source-srs")
    dem.add_argument("--dry-run", action="store_true"); dem.add_argument("--log", type=Path)
    split = sub.add_parser("split", help="split a source cloud into XY LAZ views")
    split.add_argument("source", type=Path); split.add_argument("output-pattern", type=Path)
    split.add_argument("--tile-size", type=float, default=100.0)
    split.add_argument("--origin-x", type=float, default=0.0); split.add_argument("--origin-y", type=float, default=0.0)
    split.add_argument("--target-epsg", type=int); split.add_argument("--source-srs")
    split.add_argument("--dry-run", action="store_true"); split.add_argument("--log", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "preview":
            plan = build_preview_pipeline(args.source, args.destination, voxel_size_m=args.voxel_size,
                target_epsg=args.target_epsg, source_srs=args.source_srs, bounds=args.bounds)
        elif args.command == "ground-dem":
            plan = build_ground_dem_pipeline(args.source, args.destination, resolution_m=args.resolution,
                target_epsg=args.target_epsg, source_srs=args.source_srs, ground_class=args.ground_class)
        else:
            plan = build_split_pipeline(args.source, args.output_pattern, tile_size_m=args.tile_size,
                origin_x=args.origin_x, origin_y=args.origin_y, target_epsg=args.target_epsg, source_srs=args.source_srs)
        print(json.dumps(plan, indent=2))
        if not args.dry_run:
            result = run_pdal_pipeline(plan, log_path=args.log)
            print(json.dumps({"status": "complete", "pdal": result}, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr); return 2

if __name__ == "__main__":
    raise SystemExit(main())
