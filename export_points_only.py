"""Export a COLMAP sparse PLY (points + camera frustums) to a points-only PLY."""
from pathlib import Path
import struct


def export_points_only(input_ply: Path, output_ply: Path) -> None:
    raw = input_ply.read_bytes()

    # Locate end of header
    marker = b"end_header\r\n"
    idx = raw.find(marker)
    if idx < 0:
        marker = b"end_header\n"
        idx = raw.find(marker)
    if idx < 0:
        raise ValueError("PLY file has no end_header")
    data_start = idx + len(marker)

    header_text = raw[:idx].decode("ascii", errors="replace")
    header_lines = header_text.splitlines()

    # Parse header info
    vertex_count = 0
    data_format = "ascii"
    props: list[tuple[str, str]] = []
    in_vertex = False
    for line in header_lines:
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "format":
            data_format = parts[1]
        elif parts[0] == "element":
            if parts[1] == "vertex":
                vertex_count = int(parts[2])
                in_vertex = True
            elif parts[1] == "face":
                in_vertex = False
            else:
                in_vertex = False
        elif parts[0] == "property" and in_vertex:
            props.append((parts[2], parts[1]))  # (name, type)

    if data_format != "binary_little_endian":
        raise ValueError(f"Expected binary_little_endian PLY, got {data_format}")

    # Type sizes for little-endian binary PLY
    type_size = {"float": 4, "uchar": 1, "uint8": 1, "int": 4, "double": 8}
    vertex_stride = sum(type_size[t] for _, t in props)

    # Find indices of x,y,z,red,green,blue properties
    names = [n for n, _ in props]
    try:
        xi = names.index("x"); yi = names.index("y"); zi = names.index("z")
        ri = names.index("red"); gi = names.index("green"); bi = names.index("blue")
    except ValueError as exc:
        raise ValueError(f"PLY vertex missing expected property: {exc}")

    # Extract points
    points = []
    offset = data_start
    for _ in range(vertex_count):
        rec = raw[offset:offset + vertex_stride]
        x = struct.unpack_from("<f", rec, sum(type_size[t] for _, t in props[:xi]))[0]
        y = struct.unpack_from("<f", rec, sum(type_size[t] for _, t in props[:yi]))[0]
        z = struct.unpack_from("<f", rec, sum(type_size[t] for _, t in props[:zi]))[0]
        r = rec[sum(type_size[t] for _, t in props[:ri])]
        g = rec[sum(type_size[t] for _, t in props[:gi])]
        b = rec[sum(type_size[t] for _, t in props[:bi])]
        points.append((x, y, z, r, g, b))
        offset += vertex_stride

    # Write points-only ASCII PLY
    out_lines = [
        "ply",
        "format ascii 1.0",
        f"element vertex {len(points)}",
        "property float x",
        "property float y",
        "property float z",
        "property uchar red",
        "property uchar green",
        "property uchar blue",
        "end_header",
    ]
    out_lines.extend(f"{x} {y} {z} {r} {g} {b}" for x, y, z, r, g, b in points)
    output_ply.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    print(f"Points-only PLY written: {output_ply}")
    print(f"  vertices: {len(points)}")


if __name__ == "__main__":
    export_points_only(
        Path(r"data\derived\colmap\walk_001\sparse\model.ply"),
        Path(r"data\derived\colmap\walk_001\sparse\0_points_only.ply"),
    )
