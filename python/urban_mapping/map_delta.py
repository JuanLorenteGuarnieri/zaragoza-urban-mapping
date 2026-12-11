"""Checksummed incremental UrbanMap release deltas and atomic installation."""
from __future__ import annotations
import hashlib, json, os, shutil, tempfile, uuid
from pathlib import Path
from typing import Any
from .map_package import (_atomic_json, _safe_relative, _sha256, _write_checksums,
                          validate_map_release)

DELTA_SCHEMA_VERSION = "0.1.0"


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict): raise ValueError(f"expected JSON object: {path}")
    return value


def _release(root: Path) -> tuple[Path, dict[str, Any]]:
    candidate = root.expanduser().absolute()
    if candidate.is_symlink(): raise ValueError("release path must not be a symlink")
    resolved = candidate.resolve(strict=True)
    report = validate_map_release(resolved)
    if not report["valid"] or not report["finalized"]:
        raise ValueError(f"release must be valid and finalized: {report['issues']}")
    return resolved, _load_json(resolved / "map_manifest.json")


def _write_delta_checksums(root: Path) -> None:
    entries=[]
    for current, dirs, files in os.walk(root, followlinks=False):
        base=Path(current)
        for name in list(dirs)+files:
            if (base/name).is_symlink(): raise ValueError("symlinks are forbidden in delta packages")
        for name in files:
            path=base/name
            rel=path.relative_to(root).as_posix()
            if rel != "checksums.sha256": entries.append((_sha256(path),rel))
    entries.sort(key=lambda x:x[1])
    (root/"checksums.sha256").write_text("".join(f"{h}  {p}\n" for h,p in entries),encoding="utf-8")


def create_map_delta(base_root: Path, target_root: Path, delta_root: Path) -> dict[str, Any]:
    """Create a portable delta between two finalized releases of one project."""
    base, bm = _release(base_root); target, tm = _release(target_root)
    if bm["project_id"] != tm["project_id"]: raise ValueError("base and target belong to different projects")
    for field in ("crs", "tile_scheme"):
        if bm[field] != tm[field]: raise ValueError(f"incompatible {field}; full release required")
    out=delta_root.expanduser().absolute()
    if out.exists(): raise FileExistsError(f"refusing to overwrite delta: {out}")
    old={x["tile_id"]:x for x in bm["tiles"]}; new={x["tile_id"]:x for x in tm["tiles"]}
    operations=[]
    try:
        (out/"payload").mkdir(parents=True)
        for tile_id in sorted(old.keys() | new.keys()):
            before, after=old.get(tile_id),new.get(tile_id)
            if before and not after:
                operations.append({"operation":"delete","tile_id":tile_id,"base_path":before["relative_path"]})
            elif after and (not before or before["sha256"] != after["sha256"] or before["relative_path"] != after["relative_path"]):
                payload_rel=f"payload/{tile_id}{Path(after['relative_path']).suffix}"
                payload=out.joinpath(*_safe_relative(payload_rel).parts)
                payload.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(target.joinpath(*_safe_relative(after["relative_path"]).parts),payload)
                op={"operation":"add" if not before else "replace","tile_id":tile_id,
                    "payload_path":payload_rel,"payload_sha256":_sha256(payload),"target_record":after}
                if before: op["base_path"]=before["relative_path"]
                operations.append(op)
        shutil.copyfile(target/"map_manifest.json",out/"target_map_manifest.json")
        manifest={"schema_version":DELTA_SCHEMA_VERSION,"delta_id":str(uuid.uuid4()),
                  "project_id":tm["project_id"],"base_release_id":bm["release_id"],
                  "target_release_id":tm["release_id"],"target_version":tm["version"],
                  "operations":operations,"integrity":{"algorithm":"SHA-256","verified":True}}
        _atomic_json(out/"delta_manifest.json",manifest)
        _write_delta_checksums(out)
        return validate_map_delta(out)
    except Exception:
        shutil.rmtree(out,ignore_errors=True)
        raise


def validate_map_delta(delta_root: Path) -> dict[str, Any]:
    candidate=delta_root.expanduser().absolute()
    if candidate.is_symlink(): raise ValueError("delta root must not be a symlink")
    root=candidate.resolve(strict=True); issues=[]; checked=0
    try:
        manifest=_load_json(root/"delta_manifest.json")
        if manifest.get("schema_version") != DELTA_SCHEMA_VERSION: raise ValueError("unsupported delta schema")
        target_manifest_path=root/"target_map_manifest.json"
        if target_manifest_path.is_symlink() or not target_manifest_path.is_file(): raise ValueError("target_map_manifest.json is missing or unsafe")
        target=_load_json(target_manifest_path)
        target_tiles={item.get("tile_id"):item for item in target.get("tiles",[]) if isinstance(item,dict)}
        if target.get("release_id") != manifest.get("target_release_id"): raise ValueError("target release ID mismatch")
        if target.get("project_id") != manifest.get("project_id"): raise ValueError("project ID mismatch")
        if not isinstance(manifest.get("operations"),list): raise ValueError("operations must be an array")
        seen=set()
        for op in manifest["operations"]:
            tid=op.get("tile_id")
            if not isinstance(tid,str) or tid in seen: raise ValueError("invalid or duplicate tile ID in operations")
            seen.add(tid)
            operation=op.get("operation")
            if operation not in {"add","replace","delete"}: raise ValueError("unknown delta operation")
            if operation in {"delete","replace"}:
                base_rel=_safe_relative(op.get("base_path"))
                if not base_rel.as_posix().startswith("tiles/"): raise ValueError("base tile path must be under tiles/")
            if operation == "delete":
                if tid in target_tiles: raise ValueError("deleted tile still exists in target manifest")
            else:
                if tid not in target_tiles or op.get("target_record") != target_tiles[tid]: raise ValueError("target tile record does not match target manifest")
                rel=_safe_relative(op.get("payload_path"))
                if not rel.as_posix().startswith("payload/"): raise ValueError("delta payload must be under payload/")
                path=root.joinpath(*rel.parts).resolve(strict=True); path.relative_to(root)
                if not path.is_file() or _sha256(path) != op.get("payload_sha256"): raise ValueError(f"payload hash mismatch: {rel}")
                target_rel=_safe_relative(op["target_record"].get("relative_path"))
                if not target_rel.as_posix().startswith("tiles/"): raise ValueError("target tile path must be under tiles/")
                checked+=1
        for candidate in root.rglob("*"):
            if candidate.is_symlink(): raise ValueError(f"symlink in delta package: {candidate.relative_to(root)}")
        checksum=root/"checksums.sha256"
        if checksum.is_symlink() or not checksum.is_file(): raise ValueError("delta checksums missing")
        expected={}
        for line in checksum.read_text(encoding="utf-8").splitlines():
            if not line: continue
            if len(line)<67 or line[64:66]!="  ": raise ValueError("malformed checksum line")
            digest,rel=line[:64],line[66:]
            if len(digest)!=64 or any(ch not in "0123456789abcdef" for ch in digest.lower()): raise ValueError("malformed SHA-256 digest")
            _safe_relative(rel)
            if rel in expected: raise ValueError("duplicate checksum entry")
            expected[rel]=digest
        actual={p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.name!="checksums.sha256"}
        if actual != set(expected): raise ValueError("delta checksum inventory does not match package files")
        for rel,digest in expected.items():
            if _sha256(root.joinpath(*_safe_relative(rel).parts)) != digest: raise ValueError(f"checksum mismatch: {rel}")
            checked+=1
    except (OSError,ValueError,KeyError,TypeError,json.JSONDecodeError) as exc:
        issues.append(str(exc)); manifest={}
    return {"valid":not issues,"delta_root":str(root),"operations":len(manifest.get("operations",[])),
            "files_checked":checked,"issues":issues}


def apply_map_delta(base_root: Path, delta_root: Path, destination: Path) -> dict[str, Any]:
    """Apply a delta into a new directory; existing base and destination are untouched."""
    base,bm=_release(base_root)
    delta=delta_root.expanduser().resolve(strict=True)
    report=validate_map_delta(delta)
    if not report["valid"]: raise ValueError(f"invalid delta: {report['issues']}")
    dm=_load_json(delta/"delta_manifest.json")
    if bm["release_id"] != dm["base_release_id"]: raise ValueError("delta base release ID does not match installed release")
    base_tiles={item["tile_id"]:item for item in bm["tiles"]}
    for op in dm["operations"]:
        tid=op["tile_id"]; kind=op["operation"]
        if kind == "add" and tid in base_tiles: raise ValueError(f"add operation targets existing base tile: {tid}")
        if kind in {"replace","delete"}:
            if tid not in base_tiles: raise ValueError(f"{kind} operation references absent base tile: {tid}")
            if op.get("base_path") != base_tiles[tid]["relative_path"]: raise ValueError(f"base path mismatch for tile: {tid}")
    out=destination.expanduser().absolute()
    if out.exists(): raise FileExistsError(f"destination already exists: {out}")
    out.parent.mkdir(parents=True,exist_ok=True)
    stage=Path(tempfile.mkdtemp(prefix=f".{out.name}.staging-",dir=out.parent))
    try:
        # Copy only a previously validated package; no symlinks are accepted.
        shutil.rmtree(stage)
        shutil.copytree(base,stage)
        for op in dm["operations"]:
            if op["operation"] in {"replace","delete"}:
                old=_safe_relative(op["base_path"]); old_path=stage.joinpath(*old.parts)
                if old_path.is_symlink(): raise ValueError("symlink encountered in base release")
                old_path.unlink(missing_ok=True)
            if op["operation"] in {"add","replace"}:
                record=op["target_record"]; target_rel=_safe_relative(record["relative_path"])
                target_path=stage.joinpath(*target_rel.parts); target_path.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(delta.joinpath(*_safe_relative(op["payload_path"]).parts),target_path)
        shutil.copyfile(delta/"target_map_manifest.json",stage/"map_manifest.json")
        (stage/"checksums.sha256").unlink(missing_ok=True)
        _write_checksums(stage, "checksums.sha256")
        final_report=validate_map_release(stage)
        if not final_report["valid"] or not final_report["finalized"]:
            raise ValueError(f"applied release failed validation: {final_report['issues']}")
        os.replace(stage,out)
        return {"valid":True,"destination":str(out),"release_id":dm["target_release_id"],"version":dm["target_version"]}
    except Exception:
        shutil.rmtree(stage,ignore_errors=True)
        raise
