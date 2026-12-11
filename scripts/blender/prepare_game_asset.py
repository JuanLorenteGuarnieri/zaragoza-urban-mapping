"""Prepare a reconstructed mesh for game-engine use (run inside Blender).

Usage:
  blender --background --python scripts/blender/prepare_game_asset.py -- \
    --input mesh.ply --output building.glb --lod-ratios 0.5,0.2,0.05

This is geometry preparation, not automatic retopology or texture baking.
"""
import argparse
import sys
from pathlib import Path
import bpy


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--lod-ratios", default="0.5,0.2,0.05")
    parser.add_argument("--collision-ratio", type=float, default=0.02)
    parser.add_argument("--apply-transform", action="store_true")
    return parser.parse_args(argv)


def import_mesh(path):
    suffix = Path(path).suffix.lower()
    if suffix == ".ply":
        if hasattr(bpy.ops.wm, "ply_import"):
            bpy.ops.wm.ply_import(filepath=str(path))
        else:
            bpy.ops.import_mesh.ply(filepath=str(path))
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=str(path))
    elif suffix in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        raise ValueError("input must be PLY, OBJ, GLB or glTF")


def duplicate_decimated(source, name, ratio):
    obj = source.copy()
    obj.data = source.data.copy()
    obj.name = name
    bpy.context.collection.objects.link(obj)
    modifier = obj.modifiers.new(name="UrbanLOD_Decimate", type="DECIMATE")
    modifier.ratio = ratio
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.modifier_apply(modifier=modifier.name)
    obj.select_set(False)
    return obj


def main():
    args = parse_args()
    source_path = Path(args.input).expanduser().resolve(strict=True)
    output_path = Path(args.output).expanduser().absolute()
    if output_path.exists():
        raise FileExistsError("refusing to overwrite output GLB")
    ratios = [float(v) for v in args.lod_ratios.split(",") if v.strip()]
    if any(not 0.0 < r < 1.0 for r in ratios):
        raise ValueError("all LOD ratios must be between 0 and 1")
    if not 0.0 < args.collision_ratio < 1.0:
        raise ValueError("collision ratio must be between 0 and 1")

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    import_mesh(source_path)
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if not meshes:
        raise RuntimeError("input did not produce any mesh objects; dense point clouds need meshing first")
    # Keep imported objects as LOD0, joined to create one predictable asset.
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.join()
    lod0 = bpy.context.view_layer.objects.active
    lod0.name = "UrbanAsset_LOD0"
    if args.apply_transform:
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    export_objects = [lod0]
    for index, ratio in enumerate(ratios, start=1):
        export_objects.append(duplicate_decimated(lod0, f"UrbanAsset_LOD{index}", ratio))
    collision = duplicate_decimated(lod0, "UrbanAsset_COLLISION", args.collision_ratio)
    collision.display_type = "WIRE"
    collision.hide_render = True
    export_objects.append(collision)

    bpy.ops.object.select_all(action="DESELECT")
    for obj in export_objects:
        obj.select_set(True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(output_path), export_format="GLB", use_selection=True,
                              export_apply=False, export_yup=True)
    print(f"Exported {output_path} with {len(export_objects)} mesh objects")

if __name__ == "__main__":
    main()
