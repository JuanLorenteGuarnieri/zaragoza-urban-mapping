#!/usr/bin/env python3
"""UrbanMapper workstation utility (UCP lifecycle and inspection commands)."""
from __future__ import annotations

import argparse
import json
import sys
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.las_header import inspect_las_header  # noqa: E402
from urban_mapping.map_package import (  # noqa: E402
    add_tile_asset,
    create_map_release,
    finalize_map_release,
    validate_map_release,
)
from urban_mapping.ucp import (  # noqa: E402
    append_frame,
    create_session,
    finalize_session,
    inspect_session,
    validate_session,
)
from urban_mapping.ucp_archive import import_session_zip  # noqa: E402
from urban_mapping.session_analysis import analyze_session, render_text_report  # noqa: E402
from urban_mapping.ucp_colmap import prepare_ucp_for_colmap, execute_prepared_colmap  # noqa: E402


def _print_report(report, as_json: bool) -> None:
    payload = report.to_dict()
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    print(f"UCP validation: {'PASS' if report.valid else 'FAIL'}")
    print(f"Session: {report.session_root}")
    print(f"Frames checked: {report.frames_checked}")
    print(f"Files checked: {report.files_checked}")
    for issue in report.issues:
        location = f" [{issue.path}]" if issue.path else ""
        print(f"{issue.severity.upper():7} {issue.code}{location}: {issue.message}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="urban_mapper", description="Offline Zaragoza Urban Mapping tools")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create-session", help="create an empty UCP session directory")
    create.add_argument("session_dir", type=Path)
    create.add_argument("--manufacturer", default="Unknown")
    create.add_argument("--model", default="Unknown")
    create.add_argument("--android-api", type=int, default=1)
    create.add_argument("--app-version", default="0.8.0")

    add = subparsers.add_parser("append-frame", help="copy an image into a session and index it")
    add.add_argument("session_dir", type=Path)
    add.add_argument("image", type=Path)
    add.add_argument("--timestamp-ns", type=int, required=True)
    add.add_argument("--clock-domain", required=True, help="e.g. Camera2 SENSOR_TIMESTAMP")
    add.add_argument("--width", type=int, required=True)
    add.add_argument("--height", type=int, required=True)
    add.add_argument("--kind", choices=("tracking", "keyframe", "tracking_and_keyframe"), default="keyframe")
    add.add_argument("--camera-id")
    add.add_argument("--exposure-time-ns", type=int)
    add.add_argument("--iso", type=int)
    add.add_argument("--focus-distance-diopters", type=float)

    close = subparsers.add_parser("finalize-session", help="close a populated UCP and generate checksums")
    close.add_argument("session_dir", type=Path)
    close.add_argument("--end-timestamp-ns", type=int)

    validate = subparsers.add_parser("validate-session", help="validate UCP structure, timestamps and checksums")
    validate.add_argument("session_dir", type=Path)
    validate.add_argument("--json", action="store_true", dest="as_json")

    inspect = subparsers.add_parser("inspect-session", help="print a UCP session summary")
    inspect.add_argument("session_dir", type=Path)
    inspect.add_argument("--json", action="store_true", dest="as_json")

    analyse = subparsers.add_parser(
        "analyze-session", help="analyse capture cadence, sensor streams, JPEG headers and clock compatibility"
    )
    analyse.add_argument("session_dir", type=Path)
    analyse.add_argument("--json", action="store_true", dest="as_json")
    analyse.add_argument("--output", type=Path, help="write report JSON outside the immutable UCP package")
    analyse.add_argument("--skip-image-pixels", action="store_true",
                         help="skip Pillow decoding; retain UCP, JPEG-header and timing diagnostics")

    import_zip = subparsers.add_parser(
        "import-session-zip", help="safely extract, validate and install an Android-exported UCP ZIP"
    )
    import_zip.add_argument("archive", type=Path)
    import_zip.add_argument("destination", type=Path)
    import_zip.add_argument("--max-entries", type=int, default=100_000)
    import_zip.add_argument("--max-uncompressed-gib", type=float, default=50.0)

    map_create = subparsers.add_parser("create-map-release", help="create an empty, versioned UrbanMap release")
    map_create.add_argument("release_dir", type=Path)
    map_create.add_argument("--project-id", required=True, help="stable project UUID")
    map_create.add_argument("--version", required=True, help="release version, e.g. 0.1.0-dev.1")
    map_create.add_argument("--horizontal-epsg", type=int, default=25830)
    map_create.add_argument("--vertical-datum", default="unknown", help="use 'unknown' until confirmed")
    map_create.add_argument("--tile-scheme-id", default="utm30n-100m-dev-v1")
    map_create.add_argument("--tile-size-m", type=float, default=100.0)
    map_create.add_argument("--origin-easting-m", type=float, default=500000.0)
    map_create.add_argument("--origin-northing-m", type=float, default=4600000.0)
    map_create.add_argument("--minimum-reader-version", default="0.1.0")
    map_create.add_argument("--description", default="")

    map_add = subparsers.add_parser("add-map-tile", help="copy one prepared tile asset into an open release")
    map_add.add_argument("release_dir", type=Path)
    map_add.add_argument("source_file", type=Path)
    map_add.add_argument("--tile-id", required=True)
    map_add.add_argument("--layers", required=True, help="comma-separated layer labels inside the tile asset")

    map_close = subparsers.add_parser("finalize-map-release", help="write checksums and verify a release")
    map_close.add_argument("release_dir", type=Path)

    map_validate = subparsers.add_parser("validate-map-release", help="verify release manifest, tile assets and checksums")
    map_validate.add_argument("release_dir", type=Path)
    map_validate.add_argument("--json", action="store_true", dest="as_json")

    colmap = subparsers.add_parser(
        "colmap-from-session", help="prepare and optionally execute sparse COLMAP reconstruction from a UCP session"
    )
    colmap.add_argument("session_dir", type=Path)
    colmap.add_argument("workspace", type=Path)
    colmap.add_argument("--allow-incomplete", action="store_true", help="allow a checksum-valid recovered incomplete session")
    colmap.add_argument("--include-tracking", action="store_true", help="include tracking frames as SfM images (normally keyframes only)")
    colmap.add_argument("--camera-model", choices=("SIMPLE_RADIAL", "PINHOLE", "OPENCV"), default="SIMPLE_RADIAL")
    colmap.add_argument("--calibration", type=Path, help="measured camera-intrinsics JSON; otherwise use device-profile seed or COLMAP estimation")
    colmap.add_argument("--matching", choices=("sequential", "exhaustive"), default="sequential")
    colmap.add_argument("--min-frames", type=int, default=3)
    colmap.add_argument("--dense", action="store_true", help="also plan/run GPU PatchMatch stereo (requires COLMAP CUDA build)")
    colmap.add_argument("--no-gpu", action="store_true", help="disable GPU SIFT; dense mode is not available")
    colmap.add_argument("--dry-run", action="store_true", help="prepare images and show the command plan without executing COLMAP")
    colmap.add_argument("--executable", default="colmap", help="COLMAP executable name or path")

    las_inspect = subparsers.add_parser("inspect-las", help="inspect a LAS/LAZ public header and VLRs")
    las_inspect.add_argument("source", type=Path)
    las_inspect.add_argument("--include-vlr-text", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "create-session":
            manifest = create_session(args.session_dir, manufacturer=args.manufacturer,
                                      model=args.model, android_api=args.android_api,
                                      app_version=args.app_version)
            print(f"Created UCP session: {args.session_dir}")
            print(f"Session ID: {manifest['session']['session_id']}")
            print("Status: incomplete (append frames before finalizing)")
            return 0
        if args.command == "append-frame":
            record = append_frame(args.session_dir, args.image,
                                  timestamp_monotonic_ns=args.timestamp_ns,
                                  clock_domain=args.clock_domain, width=args.width, height=args.height,
                                  kind=args.kind, camera_id=args.camera_id,
                                  exposure_time_ns=args.exposure_time_ns, iso=args.iso,
                                  focus_distance_diopters=args.focus_distance_diopters)
            print(f"Added {record['frame_id']} -> {record['relative_path']}")
            print(f"SHA-256: {record['sha256']}")
            return 0
        if args.command == "finalize-session":
            report = finalize_session(args.session_dir, end_monotonic_ns=args.end_timestamp_ns)
            _print_report(report, as_json=False)
            return 0 if report.valid else 1
        if args.command == "validate-session":
            report = validate_session(args.session_dir)
            _print_report(report, as_json=args.as_json)
            return 0 if report.valid else 1
        if args.command == "inspect-session":
            summary = inspect_session(args.session_dir)
            print(json.dumps(summary, indent=2, ensure_ascii=False) if args.as_json else
                  "\n".join(f"{key}: {value}" for key, value in summary.items()))
            return 0
        if args.command == "analyze-session":
            report = analyze_session(args.session_dir, image_pixel_analysis=not args.skip_image_pixels)
            rendered = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
            if args.output is not None:
                output = Path(os.path.abspath(args.output.expanduser()))
                session_root = args.session_dir.expanduser().resolve(strict=True)
                # Check both the lexical destination and its resolved target.
                # A symlink within the UCP may point outside it; replacing that
                # symlink would still mutate the immutable package directory.
                for candidate in (output, output.resolve(strict=False)):
                    try:
                        candidate.relative_to(session_root)
                    except ValueError:
                        continue
                    raise ValueError("analysis report must be written outside the UCP package; writing inside would invalidate checksums")
                output.parent.mkdir(parents=True, exist_ok=True)
                descriptor, temporary_name = tempfile.mkstemp(prefix=f".{output.name}.", suffix=".tmp", dir=output.parent)
                try:
                    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                        handle.write(rendered)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(temporary_name, output)
                except Exception:
                    try:
                        os.unlink(temporary_name)
                    except OSError:
                        pass
                    raise
                print(f"Analysis report written: {output}")
                print(f"UCP validation: {'PASS' if report['validation']['valid'] else 'FAIL'}")
            elif args.as_json:
                print(rendered, end="")
            else:
                print(render_text_report(report))
            return 0 if report["validation"]["valid"] else 1
        if args.command == "import-session-zip":
            if args.max_uncompressed_gib <= 0:
                raise ValueError("--max-uncompressed-gib must be positive")
            result = import_session_zip(
                args.archive, args.destination,
                max_entries=args.max_entries,
                max_uncompressed_bytes=int(args.max_uncompressed_gib * 1024**3),
            )
            print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
            return 0 if result.validation.valid else 1
        if args.command == "create-map-release":
            manifest = create_map_release(
                args.release_dir, project_id=args.project_id, version=args.version,
                horizontal_epsg=args.horizontal_epsg, vertical_datum=args.vertical_datum,
                tile_scheme_id=args.tile_scheme_id, tile_size_m=args.tile_size_m,
                origin_easting_m=args.origin_easting_m, origin_northing_m=args.origin_northing_m,
                minimum_reader_version=args.minimum_reader_version, description=args.description)
            print(f"Created open UrbanMap release: {args.release_dir}")
            print(f"Release ID: {manifest['release_id']} | version: {manifest['version']}")
            return 0
        if args.command == "add-map-tile":
            layers = [item.strip() for item in args.layers.split(",") if item.strip()]
            record = add_tile_asset(args.release_dir, args.source_file, tile_id=args.tile_id, layers=layers)
            print(f"Added tile {record['tile_id']} -> {record['relative_path']}")
            print(f"SHA-256: {record['sha256']}")
            return 0
        if args.command == "finalize-map-release":
            report = finalize_map_release(args.release_dir)
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0 if report["valid"] else 1
        if args.command == "colmap-from-session":
            if args.min_frames < 3:
                raise ValueError("--min-frames must be at least 3")
            prepared = prepare_ucp_for_colmap(
                args.session_dir,
                args.workspace,
                allow_incomplete=args.allow_incomplete,
                include_tracking=args.include_tracking,
                camera_model=args.camera_model,
                calibration_file=args.calibration,
                matching=args.matching,
                use_gpu=not args.no_gpu,
                dense=args.dense,
                min_frames=args.min_frames,
            )
            executed = execute_prepared_colmap(
                args.workspace,
                executable=args.executable,
                dry_run=args.dry_run,
            )
            print(json.dumps(executed, indent=2, ensure_ascii=False))
            if args.dry_run:
                print("COLMAP was not executed. Review colmap_plan.json, then rerun without --dry-run.")
                return 0
            execution_status = executed.get("execution", {}).get("status")
            return 0 if execution_status == "commands_completed" else 1
        if args.command == "inspect-las":
            report = inspect_las_header(args.source, include_vlr_text=args.include_vlr_text)
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0
        if args.command == "validate-map-release":
            report = validate_map_release(args.release_dir)
            print(json.dumps(report, indent=2, ensure_ascii=False) if args.as_json else
                  f"UrbanMap release: {'PASS' if report['valid'] else 'FAIL'}\n"
                  f"Tiles: {report['tiles']} | files checked: {report['files_checked']} | "
                  f"finalized: {report['finalized']}\n" +
                  "\n".join(f"{issue['severity'].upper()} {issue['code']}: {issue['message']}"
                            for issue in report['issues']))
            return 0 if report["valid"] else 1
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
