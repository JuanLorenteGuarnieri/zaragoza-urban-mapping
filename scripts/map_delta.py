#!/usr/bin/env python3
"""Create, validate and apply incremental UrbanMap release packages."""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"python"))
from urban_mapping.map_delta import create_map_delta,validate_map_delta,apply_map_delta

def main(argv=None):
 p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest="command",required=True)
 c=sub.add_parser("create"); c.add_argument("base",type=Path); c.add_argument("target",type=Path); c.add_argument("delta",type=Path)
 v=sub.add_parser("validate"); v.add_argument("delta",type=Path)
 a=sub.add_parser("apply"); a.add_argument("base",type=Path); a.add_argument("delta",type=Path); a.add_argument("destination",type=Path)
 x=p.parse_args(argv)
 try:
  if x.command=="create": result=create_map_delta(x.base,x.target,x.delta)
  elif x.command=="validate": result=validate_map_delta(x.delta)
  else: result=apply_map_delta(x.base,x.delta,x.destination)
  print(json.dumps(result,indent=2)); return 0 if result.get("valid",False) else 1
 except (OSError,ValueError,KeyError,TypeError) as e:
  print(f"error: {e}",file=sys.stderr); return 2
if __name__=="__main__": raise SystemExit(main())
