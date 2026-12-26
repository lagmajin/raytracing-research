#!/usr/bin/env python3
"""Convert a single ASCII or binary STL mesh to an .rt scene or triangle rows."""
import argparse
import math
from pathlib import Path
import re
import struct
import sys

from ply_to_rt import PlyError, convert, dxr_precision_info, scene_text, shape_lines, write_output

MAX_FACETS = 100_000
MAX_BYTES = 64 * 1024 * 1024


def _number(token):
    try:
        value = float(token)
    except ValueError as exc:
        raise PlyError("invalid STL floating-point value") from exc
    if not math.isfinite(value):
        raise PlyError("non-finite STL value")
    return value


def _ascii(data):
    try:
        lines = [line.split() for line in data.decode("ascii").splitlines() if line.strip()]
    except UnicodeDecodeError as exc:
        raise PlyError("ASCII STL contains non-ASCII data") from exc
    if not lines or lines[0][0].lower() != "solid":
        raise PlyError("ASCII STL must begin with solid")
    faces = []
    i = 1
    while i < len(lines) and lines[i][0].lower() != "endsolid":
        if len(faces) >= MAX_FACETS:
            raise PlyError("STL facet count exceeds the safety limit")
        if i + 6 >= len(lines):
            raise PlyError("truncated ASCII STL facet")
        facet, outer, a, b, c, endloop, endfacet = lines[i:i+7]
        if len(facet) != 5 or [s.lower() for s in facet[:2]] != ["facet", "normal"]:
            raise PlyError("expected facet normal and three values")
        tuple(map(_number, facet[2:]))
        if [s.lower() for s in outer] != ["outer", "loop"]:
            raise PlyError("expected outer loop")
        vertices = []
        for vertex in (a, b, c):
            if len(vertex) != 4 or vertex[0].lower() != "vertex":
                raise PlyError("expected exactly three vertex rows")
            vertices.append(tuple(map(_number, vertex[1:])))
        if [s.lower() for s in endloop] != ["endloop"] or [s.lower() for s in endfacet] != ["endfacet"]:
            raise PlyError("expected endloop and endfacet")
        faces.append(vertices)
        i += 7
    if i >= len(lines) or lines[i][0].lower() != "endsolid":
        raise PlyError("missing endsolid")
    if i != len(lines) - 1:
        raise PlyError("unexpected data after endsolid; multiple solids are not supported")
    return faces, False


def load_stl(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise PlyError("STL file exceeds the 64 MiB safety limit")
    # Binary headers may start with 'solid'; exact binary length wins.
    if len(data) >= 84:
        count = struct.unpack_from("<I", data, 80)[0]
        if len(data) == 84 + 50 * count:
            if count > MAX_FACETS:
                raise PlyError("STL facet count exceeds the safety limit")
            faces, attributes = [], False
            for i in range(count):
                values = struct.unpack_from("<12fH", data, 84 + 50*i)
                if not all(math.isfinite(q) for q in values[:12]):
                    raise PlyError("non-finite binary STL value")
                faces.append([tuple(values[j:j+3]) for j in (3, 6, 9)])
                attributes |= values[12] != 0
            return faces, attributes
    if data.lstrip().lower().startswith(b"solid"):
        return _ascii(data)
    raise PlyError("invalid or truncated binary STL length")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input")
    parser.add_argument("output", help=".rt output, or - for stdout")
    parser.add_argument("--material", default="stl_mesh")
    parser.add_argument("--color", type=float, nargs=3, default=(.68, .72, .78))
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--translate", type=float, nargs=3, default=(0., 0., 0.))
    parser.add_argument("--size", type=int, nargs=2, default=(640, 400))
    parser.add_argument("--shapes-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", args.material):
        parser.error("--material must be a single .rt identifier")
    if not math.isfinite(args.scale) or args.scale <= 0:
        parser.error("--scale must be finite and positive")
    if not all(math.isfinite(q) for q in (*args.translate, *args.color)):
        parser.error("translation and color must be finite")
    if any(q < 0 or q > 1 for q in args.color):
        parser.error("--color values must be in [0,1]")
    if any(q < 1 or q > 16384 for q in args.size):
        parser.error("--size values must be in [1,16384]")
    if args.output == "-" and args.force:
        parser.error("--force requires an output file")
    source = Path(args.input).resolve()
    dest = Path(args.output).resolve() if args.output != "-" else None
    if dest is not None and source == dest:
        parser.error("output must not overwrite the input STL")
    try:
        faces, attributes = load_stl(source)
        vertices = [p for face in faces for p in face]
        polygons = [tuple(range(3*i, 3*i+3)) for i in range(len(faces))]
        triangles = convert(vertices, polygons, args.material, args.scale, args.translate)
        output = ("\n".join(shape_lines(triangles, args.material)) + "\n" if args.shapes_only
                  else scene_text(triangles, args.material, args.color, *args.size))
        if dest is None:
            sys.stdout.write(output)
        else:
            write_output(dest, output, args.force)
        if attributes:
            print("stl_to_rt: info: nonzero binary facet attributes (possibly color) are not preserved", file=sys.stderr)
        for message in dxr_precision_info(triangles):
            print("stl_to_rt: info: " + message, file=sys.stderr)
    except (OSError, PlyError) as exc:
        print(f"stl_to_rt: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
