"""CLI and one tiny CPU render for tools/ply_to_rt.py."""
from pathlib import Path
import math
import struct
import subprocess
import sys
import tempfile

CONVERTER = Path(__file__).resolve().parents[1] / "tools" / "ply_to_rt.py"


def write_lines(path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def run_convert(*args, ok=True):
    result = subprocess.run([sys.executable, str(CONVERTER), *map(str, args)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert (result.returncode == 0) == ok, result.stderr
    return result


def ascii_mesh(path):
    write_lines(path, [
        "ply", "format ascii 1.0", "comment xyz order is deliberately shuffled",
        "element vertex 5", "property uchar quality", "property uchar red",
        "property uchar green", "property uchar blue", "property uchar alpha", "property float z",
        "property float nx", "property float x", "property float confidence",
        "property float ny", "property float y", "property float nz",
        "property float u", "property float v",
        "element face 2", "property list uchar int vertex_indices",
        "property uchar label", "property list uchar float ignored_values", "end_header",
        "255 240 60 30 255 0 0 0 .2 0 0 1 0 0",
        "254 230 70 35 255 0 0 1 .3 0 0 1 1 0",
        "253 220 80 40 255 0 0 1 .4 0 1 1 1 1",
        "252 210 90 45 255 0 0 0 .5 0 1 1 0 1",
        "251 200 100 50 255 0 0 1.35 .6 0 .5 1 .9 .5",
        "4 0 1 2 3 7 4 0 0 1 0", "3 1 4 2 8 2 .2 .8"])


def binary_mesh(path):
    header = "\n".join(("ply", "format binary_little_endian 1.0", "element vertex 4",
        "property float z", "property uchar quality", "property float y", "property float x",
        "element face 1", "property list uchar ushort vertex_indices", "property uchar tag",
        "end_header", "")).encode("ascii")
    with path.open("wb") as stream:
        stream.write(header)
        for x, y in ((0, 0), (1, 0), (1, 1), (0, 1)):
            stream.write(struct.pack("<fBff", 0., 200, y, x))
        stream.write(struct.pack("<B4HB", 4, 0, 1, 2, 3, 9))


def big_endian_mesh(path):
    header = "\n".join(("ply", "format binary_big_endian 1.0", "element vertex 4",
        "property float z", "property uchar quality", "property float y", "property float x",
        "element face 1", "property list uchar ushort vertex_indices", "property uchar tag",
        "end_header", "")).encode("ascii")
    with path.open("wb") as stream:
        stream.write(header)
        for x, y in ((0, 0), (1, 0), (1, 1), (0, 1)):
            stream.write(struct.pack(">fBff", 0., 200, y, x))
        stream.write(struct.pack(">B4HB", 4, 0, 1, 2, 3, 9))


def precision_mesh(path, binary=False):
    mode = "binary_little_endian" if binary else "ascii"
    header = ["ply", f"format {mode} 1.0", "element vertex 3", "property float x",
              "property float y", "property float z", "element face 1",
              "property list uchar int vertex_indices", "end_header"]
    points = ((.1, .1, 0.), (1.3, .1, 0.), (.1, 1.7, 0.))
    if not binary:
        write_lines(path, [*header, *("{} {} {}".format(*p) for p in points), "3 0 1 2"])
        return
    with path.open("wb") as stream:
        stream.write(("\n".join(header) + "\n").encode("ascii"))
        for point in points:
            stream.write(struct.pack("<fff", *point))
        stream.write(struct.pack("<B3i", 3, 0, 1, 2))


def bad_ascii(path, vertices, face):
    write_lines(path, ["ply", "format ascii 1.0", "element vertex 4", "property float x",
        "property float y", "property float z", "element face 1",
        "property list uchar int vertex_indices", "end_header", *vertices.splitlines(), face])


def polygon_mesh(path, points, order, scalar_type="float"):
    lines = ["ply", "format ascii 1.0", f"element vertex {len(points)}",
             f"property {scalar_type} x", f"property {scalar_type} y", f"property {scalar_type} z",
             "element face 1", "property list uchar int vertex_indices", "end_header"]
    lines.extend("{} {} {}".format(*(format(q, ".17g") for q in point)) for point in points)
    lines.append(str(len(order)) + " " + " ".join(map(str, order)))
    write_lines(path, lines)


def attributed_triangle(path):
    write_lines(path, ["ply", "format ascii 1.0", "element vertex 3",
        "property float x", "property float y", "property float z",
        "property float nx", "property float ny", "property float nz",
        "property float u", "property float v", "element face 1",
        "property list uchar int vertex_indices", "end_header",
        "-1 -1 0 0 0 1 .1 .1", "1 -1 0 0 1 1 .9 .2", "0 1 0 1 0 1 .2 .9",
        "3 0 1 2"])


def read_pfm(path):
    with path.open("rb") as stream:
        magic = stream.readline().strip()
        width, height = map(int, stream.readline().split())
        scale = float(stream.readline())
        data = stream.read()
    assert magic == b"PF" and scale != 0
    endian = "<" if scale < 0 else ">"
    count = width * height * 3
    assert len(data) == count * 4, f"bad PFM payload in {path}"
    values = struct.unpack(endian + str(count) + "f", data)
    assert all(math.isfinite(value) for value in values), f"non-finite values in {path}"
    return width, height, values


def main(exe, dxr_exe=None, aov_exe=None):
    aov_exe = aov_exe or exe.with_name("rt_aov"+exe.suffix)
    if dxr_exe is not None and not dxr_exe.is_file():
        raise SystemExit(f"DXR executable not found: {dxr_exe}")
    if not aov_exe.is_file():
        raise SystemExit(f"AOV executable not found: {aov_exe}")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source, scene, frame = root / "ascii.ply", root / "mesh.rt", root / "mesh.pfm"
        ascii_mesh(source)
        result = run_convert(source, scene, "--material", "bronze", "--color", ".7", ".3", ".1",
                    "--scale", "2", "--translate", "1", "0", "-2", "--size", "32", "32")
        assert "normal" in result.stderr and "nx" in result.stderr and "ny" in result.stderr
        assert "UV/texture-coordinate" in result.stderr and "u, v" in result.stderr
        assert "PLY vertex color properties" in result.stderr and "red, green, blue, alpha" in result.stderr
        text = scene.read_text(encoding="utf-8")
        assert text.startswith("size 32 32\ncamera ")
        assert text.count("triangle bronze ") == 3 and "quad ply_to_rt_key " in text
        obj = root / "attributes.obj"
        result = run_convert(source, obj, "--format", "obj", "--scale", "2", "--translate", "1", "0", "-2")
        obj_text = obj.read_text(encoding="utf-8").splitlines()
        assert sum(line.startswith("v ") for line in obj_text) == 5
        assert sum(line.startswith("vt ") for line in obj_text) == 5
        assert sum(line.startswith("vn ") for line in obj_text) == 5
        assert obj_text[-2].startswith("f 1/1/1 2/2/2 3/3/3 4/4/4")
        assert obj_text[-1].startswith("f 2/2/2 5/5/5 3/3/3")
        assert "vertex normal properties" not in result.stderr
        assert "UV/texture-coordinate properties" not in result.stderr
        assert obj_text[1] == "v 1 0 -2", "scale then translation should affect OBJ positions"
        assert run_convert(source, root / "invalid.obj", "--format", "obj", "--shapes-only", ok=False)
        subprocess.run([str(exe), str(scene), str(frame), "1", "17", "2"], check=True,
                       stdout=subprocess.DEVNULL)
        header, dims, scale, payload = frame.read_bytes().split(b"\n", 3)
        assert header == b"PF" and dims == b"32 32" and float(scale) == -1.
        values = struct.unpack("<3072f", payload)
        assert any(value > 0 for value in values) and all(value == value for value in values)

        # Exercise the generated OBJ through the C++ Scene loader, inspect its
        # interpolated attributes with rt_aov, then render the same scene on CPU/DXR.
        attr_ply, attr_obj = root / "known-attributes.ply", root / "known-attributes.obj"
        attr_scene = root / "known-attributes.rt"
        attributed_triangle(attr_ply)
        run_convert(attr_ply, attr_obj, "--format", "obj")
        attr_scene.write_text("\n".join(("size 32 32",
            "camera 0 0 4 0 0 0 0 1 0 40", "material mesh diffuse 0.7 0.7 0.7",
            f"obj mesh {attr_obj.name}", "")), encoding="ascii")
        aov_prefix = root / "known-attributes-aov" / "frame"
        aov_prefix.parent.mkdir()
        aov_run = subprocess.run([str(aov_exe), str(attr_scene), str(aov_prefix)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        assert aov_run.returncode == 0, aov_run.stderr
        width, height, uv_values = read_pfm(Path(str(aov_prefix) + ".uv.pfm"))
        _, _, normal_values = read_pfm(Path(str(aov_prefix) + ".normal.pfm"))
        hit_samples = []
        for i in range(width * height):
            u, v = uv_values[3*i:3*i+2]
            nx, ny, nz = normal_values[3*i:3*i+3]
            if .29 < u < .41 and .46 < v < .60:
                hit_samples.append((u, v, nx, ny, nz))
        assert hit_samples, "C++ OBJ loader did not preserve and interpolate the non-default UVs"
        assert any(nx > .1 and ny > .05 and nz > .5 for _, _, nx, ny, nz in hit_samples), \
            f"C++ OBJ loader did not preserve and interpolate the non-geometric vertex normals: {hit_samples[:5]}"

        cpu_attr_pfm = root / "known-attributes-cpu.pfm"
        subprocess.run([str(exe), str(attr_scene), str(cpu_attr_pfm), "1", "19", "2"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        cpu_w, cpu_h, cpu_values = read_pfm(cpu_attr_pfm)
        assert (cpu_w, cpu_h) == (32, 32) and all(math.isfinite(value) for value in cpu_values)
        if dxr_exe is not None:
            dxr_attr_pfm = root / "known-attributes-dxr.pfm"
            subprocess.run([str(dxr_exe), str(attr_scene), str(dxr_attr_pfm), "1", "19", "2", "--no-stats"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                           timeout=120)
            dxr_w, dxr_h, dxr_values = read_pfm(dxr_attr_pfm)
            assert (dxr_w, dxr_h) == (32, 32) and all(math.isfinite(value) for value in dxr_values)

        rows = root / "rows.rt"
        run_convert(source, rows, "--shapes-only", "--material", "existing_material")
        lines = rows.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 3 and all(line.startswith("triangle existing_material ") for line in lines)
        streamed = run_convert(source, "-", "--shapes-only", "--material", "existing_material")
        assert streamed.stdout.startswith("triangle existing_material ")
        assert "PLY vertex normal" in streamed.stderr and "PLY UV/texture-coordinate" in streamed.stderr
        assert "PLY vertex color properties" in streamed.stderr
        assert "PLY vertex normal" not in streamed.stdout and "PLY UV/texture-coordinate" not in streamed.stdout
        assert "PLY vertex color properties" not in streamed.stdout

        binary, binary_rows = root / "binary.ply", root / "binary.rt"
        binary_mesh(binary)
        result = run_convert(binary, binary_rows, "--shapes-only", "--material", "mesh")
        assert "PLY vertex normal" not in result.stderr and "UV/texture-coordinate" not in result.stderr
        assert "PLY vertex color properties" not in result.stderr
        assert len(binary_rows.read_text(encoding="utf-8").splitlines()) == 2
        big, big_rows = root / "big-endian.ply", root / "big-endian.rt"
        big_endian_mesh(big)
        run_convert(big, big_rows, "--shapes-only", "--material", "mesh")
        assert len(big_rows.read_text(encoding="utf-8").splitlines()) == 2

        face_uv = root / "face-uv.ply"
        write_lines(face_uv, ["ply", "format ascii 1.0", "element vertex 4",
            "property float x", "property float y", "property float z", "element face 1",
            "property list uchar int vertex_indices", "property list uchar float texcoord", "end_header",
            "0 0 0", "1 0 0", "1 1 0", "0 1 0",
            "5 0 1 2 3 0 10 0 0 1 0 1 1 0 1 0 0"])
        face_uv_obj = root / "face-uv.obj"
        run_convert(face_uv, face_uv_obj, "--format", "obj")
        face_uv_lines = face_uv_obj.read_text(encoding="utf-8").splitlines()
        assert sum(line.startswith("vt ") for line in face_uv_lines) == 4
        assert face_uv_lines[-1] == "f 1/1 2/2 3/3 4/4"
        bad_face_uv = root / "bad-face-uv.ply"
        write_lines(bad_face_uv, ["ply", "format ascii 1.0", "element vertex 3",
            "property float x", "property float y", "property float z", "element face 1",
            "property list uchar int vertex_indices", "property list uchar float texcoord", "end_header",
            "0 0 0", "1 0 0", "0 1 0", "3 0 1 2 4 0 0 1 0"])
        run_convert(bad_face_uv, root / "bad-face-uv.obj", "--format", "obj", ok=False)
        incomplete_normal = root / "incomplete-normal.ply"
        write_lines(incomplete_normal, ["ply", "format ascii 1.0", "element vertex 3",
            "property float x", "property float y", "property float z", "property float nx",
            "property float ny", "element face 1", "property list uchar int vertex_indices", "end_header",
            "0 0 0 0 0", "1 0 0 0 0", "0 1 0 0 0", "3 0 1 2"])
        result = run_convert(incomplete_normal, root / "incomplete-normal.obj", "--format", "obj", ok=False)
        assert "complete supported vertex normal triplet" in result.stderr

        open_triangle, closed_triangle = root / "open-triangle.ply", root / "closed-triangle.ply"
        triangle_points = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)]
        polygon_mesh(open_triangle, triangle_points, [0,1,2])
        polygon_mesh(closed_triangle, triangle_points, [0,1,2,0])
        open_rows, closed_rows = root / "open-triangle.rt", root / "closed-triangle.rt"
        run_convert(open_triangle, open_rows, "--shapes-only")
        run_convert(closed_triangle, closed_rows, "--shapes-only")
        assert open_rows.read_bytes() == closed_rows.read_bytes()

        precision_ascii, precision_binary = root / "precision-ascii.ply", root / "precision-binary.ply"
        precision_ascii_rows, precision_binary_rows = root / "precision-ascii.rt", root / "precision-binary.rt"
        precision_mesh(precision_ascii)
        precision_mesh(precision_binary, binary=True)
        run_convert(precision_ascii, precision_ascii_rows, "--shapes-only")
        run_convert(precision_binary, precision_binary_rows, "--shapes-only")
        assert precision_ascii_rows.read_bytes() == precision_binary_rows.read_bytes(), \
            "ASCII float coordinates must round like binary float32 coordinates"
        out_of_float32 = root / "float32-overflow.ply"
        precision_mesh(out_of_float32)
        text = out_of_float32.read_text(encoding="ascii").replace("0.1 0.1 0.0", "1e40 0.1 0.0", 1)
        out_of_float32.write_text(text, encoding="ascii")
        result = run_convert(out_of_float32, root / "float32-overflow.rt", "--shapes-only", ok=False)
        assert "float32" in result.stderr

        far = root / "far-plane.ply"
        polygon_mesh(far, [(0,0,1e20), (1,0,1e20), (0,1,1e20)], [0,1,2])
        result = run_convert(far, root / "far-auto.rt", ok=False)
        assert "auto-camera offset is lost" in result.stderr
        run_convert(far, root / "far-rows.rt", "--shapes-only")
        recentered = root / "far-recentered.rt"
        far_z = struct.unpack("<f", struct.pack("<f", 1e20))[0]
        run_convert(far, recentered, "--translate", "0", "0", format(-far_z, ".17g"))
        assert "camera " in recentered.read_text(encoding="utf-8")

        subfloat = root / "subfloat-geometry.ply"
        polygon_mesh(subfloat, [(1e20,0,0), (1e20+1e10,0,0), (1e20,1e10,0)],
                     [0,1,2], scalar_type="double")
        result = run_convert(subfloat, root / "subfloat-geometry.rt", "--shapes-only")
        assert "collapse after DXR float32" in result.stderr

        pentagon = root / "pentagon.ply"
        points = [(math.cos(2*math.pi*i/5), math.sin(2*math.pi*i/5), 0.) for i in range(5)]
        polygon_mesh(pentagon, points, list(range(5)))
        points_f32 = [tuple(struct.unpack("<f", struct.pack("<f", q))[0] for q in p) for p in points]
        pentagon_rows = root / "pentagon.rt"
        run_convert(pentagon, pentagon_rows, "--shapes-only")
        penta_lines = pentagon_rows.read_text(encoding="utf-8").splitlines()
        assert len(penta_lines) == 3
        tri_area = 0.
        for line in penta_lines:
            values = list(map(float, line.split()[2:]))
            ux, uy, uz, vx, vy, vz = values[3:]
            cross_z = ux*vy - uy*vx
            assert cross_z > 0, "fan triangulation must preserve the input winding"
            tri_area += cross_z * .5
        polygon_area = .5 * sum(points_f32[i][0]*points_f32[(i+1) % 5][1] -
                                points_f32[(i+1) % 5][0]*points_f32[i][1] for i in range(5))
        assert abs(tri_area - polygon_area) < 1e-12
        clockwise = root / "clockwise.ply"
        polygon_mesh(clockwise, points, list(reversed(range(5))))
        clockwise_rows = root / "clockwise.rt"
        run_convert(clockwise, clockwise_rows, "--shapes-only")
        for line in clockwise_rows.read_text(encoding="utf-8").splitlines():
            values = list(map(float, line.split()[2:]))
            assert values[3]*values[7] - values[4]*values[6] < 0

        invalid = root / "invalid.ply"
        base = "0 0 0\n1 0 0\n1 1 0\n0 1 0"
        cases = ((base, "4 0 1 9 3"),
                 ("0 0 0\n1 0 0\n1 1 0\n0 nan 0", "4 0 1 2 3"),
                 (base, "3 0 1"),
                 ("0 0 0\n1 0 0\n.4 .4 0\n0 1 0", "4 0 1 2 3"))
        for index, (vertices, face) in enumerate(cases):
            bad_ascii(invalid, vertices, face)
            run_convert(invalid, root / f"bad-{index}.rt", "--shapes-only", ok=False)

        star = root / "star.ply"
        order = [0, 2, 4, 1, 3]
        polygon_mesh(star, points, order)
        run_convert(star, root / "star.rt", "--shapes-only", ok=False)
        nonplanar = root / "nonplanar.ply"
        polygon_mesh(nonplanar, [(0,0,0), (1,0,0), (1,1,.2), (0,1,0)], [0,1,2,3])
        run_convert(nonplanar, root / "nonplanar.rt", "--shapes-only", ok=False)
        malformed_header = root / "malformed-header.ply"
        write_lines(malformed_header, ["ply", "format ascii 1.0", "element vertex 3",
            "property float x", "property float y", "property float z", "element face 1",
            "property list uchar int vertex_indices", "end_header extra", "0 0 0", "1 0 0",
            "0 1 0", "3 0 1 2"])
        run_convert(malformed_header, root / "malformed-header.rt", "--shapes-only", ok=False)
        trailing = root / "trailing.ply"
        polygon_mesh(trailing, [(0,0,0), (1,0,0), (0,1,0)], [0,1,2])
        with trailing.open("a", encoding="ascii") as stream:
            stream.write("unexpected extra record\n")
        run_convert(trailing, root / "trailing.rt", "--shapes-only", ok=False)
        binary_trailing = root / "binary-trailing.ply"
        binary_mesh(binary_trailing)
        with binary_trailing.open("ab") as stream:
            stream.write(b"x")
        run_convert(binary_trailing, root / "binary-trailing.rt", "--shapes-only", ok=False)
        long_header = root / "long-header.ply"
        long_header.write_bytes(b"ply\ncomment " + b"x" * 65_536 + b"\n")
        run_convert(long_header, root / "long-header.rt", "--shapes-only", ok=False)

        protected = root / "protected.rt"
        protected.write_text("keep this file\n", encoding="utf-8")
        original_protected = protected.read_bytes()
        result = run_convert(source, protected, "--shapes-only", ok=False)
        assert "already exists" in result.stderr and protected.read_bytes() == original_protected
        run_convert(source, protected, "--shapes-only", "--force")
        assert protected.read_text(encoding="utf-8").startswith("triangle ply_mesh ")
        source_bytes = source.read_bytes()
        result = run_convert(source, source, "--shapes-only", "--force", ok=False)
        assert "must not overwrite" in result.stderr and source.read_bytes() == source_bytes

        protected.write_bytes(original_protected)
        bad_ascii(invalid, base, "4 0 1 9 3")
        run_convert(invalid, protected, "--shapes-only", "--force", ok=False)
        assert protected.read_bytes() == original_protected, "failed conversion must preserve existing output"

        short = root / "short.ply"
        short.write_bytes("\n".join(("ply", "format binary_little_endian 1.0", "element vertex 3",
            "property float x", "property float y", "property float z", "element face 1",
            "property list uchar int vertex_indices", "end_header", "")).encode("ascii") +
            struct.pack("<fff", 0., 0., 0.))
        run_convert(short, root / "short.rt", "--shapes-only", ok=False)
    print("ply_to_rt CLI checks passed (OBJ C++ normal/UV AOV; CPU and DXR rendered)")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3, 4):
        raise SystemExit("usage: ply_to_rt_cli.py build/rt_render.exe [build/rt_dxr.exe [build/rt_aov.exe]]")
    main(Path(sys.argv[1]).resolve(),
         Path(sys.argv[2]).resolve() if len(sys.argv) >= 3 else None,
         Path(sys.argv[3]).resolve() if len(sys.argv) >= 4 else None)
