#!/usr/bin/env python3
"""Plan or run an offline COLMAP SfM/MVS reconstruction."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from urban_mapping.colmap_pipeline import build_colmap_plan, run_colmap_plan, write_plan  # noqa: E402

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("image_dir", type=Path); p.add_argument("workspace", type=Path)
    p.add_argument("--camera-model", default="OPENCV"); p.add_argument("--per-image-camera", action="store_true")
    p.add_argument("--matching", choices=("sequential","exhaustive"), default="sequential")
    p.add_argument("--dense", action="store_true"); p.add_argument("--cpu", action="store_true")
    p.add_argument("--dry-run", action="store_true"); p.add_argument("--save-plan", type=Path)
    a=p.parse_args(argv)
    try:
        commands=build_colmap_plan(a.image_dir,a.workspace,camera_model=a.camera_model,
            single_camera=not a.per_image_camera,matching=a.matching,dense=a.dense,use_gpu=not a.cpu)
        if a.save_plan: write_plan(a.save_plan,commands)
        results=run_colmap_plan(commands,dry_run=a.dry_run)
        print(json.dumps(results,indent=2)); return 0
    except (OSError,ValueError,RuntimeError) as e:
        print(f"error: {e}",file=sys.stderr); return 2
if __name__ == "__main__": raise SystemExit(main())
