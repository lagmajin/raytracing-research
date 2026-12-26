#!/usr/bin/env python3
"""Convert an ASCII or binary-little-endian PLY mesh into .rt triangles."""
import argparse
import math
import os
from pathlib import Path
import re
import struct
import sys
import tempfile


class PlyError(ValueError):
    pass


TYPES = {
    "char": ("b", True), "int8": ("b", True),
    "uchar": ("B", True), "uint8": ("B", True),
    "short": ("h", True), "int16": ("h", True),
    "ushort": ("H", True), "uint16": ("H", True),
    "int": ("i", True), "int32": ("i", True),
    "uint": ("I", True), "uint32": ("I", True),
    "float": ("f", False), "float32": ("f", False),
    "double": ("d", False), "float64": ("d", False),
}
INT_RANGES = {
    "b": (-128, 127), "B": (0, 255), "h": (-32768, 32767),
    "H": (0, 65535), "i": (-2147483648, 2147483647),
    "I": (0, 4294967295),
}
MAX_VERTICES = 100_000
MAX_FACES = 100_000
MAX_POLYGON_SIZE = 100_000
MAX_FACE_INDICES = 500_000
MAX_TOTAL_RECORDS = 250_000
MAX_TOTAL_SCALARS = 20_000_000
MAX_TOTAL_LIST_ITEMS = 2_000_000
MAX_HEADER_LINE_BYTES = 65_536
MAX_HEADER_BYTES = 4_194_304
MAX_ASCII_ROW_BYTES = 8_388_608


def _header(stream):
    magic = stream.readline(MAX_HEADER_LINE_BYTES + 1)
    if len(magic) > MAX_HEADER_LINE_BYTES:
        raise PlyError("PLY header line is too long")
    if magic.strip() != b"ply":
        raise PlyError("missing PLY magic header")
    mode = None
    elements = []
    current = None
    header_bytes = len(magic)
    for _ in range(10_000):
        raw = stream.readline(MAX_HEADER_LINE_BYTES + 1)
        if not raw:
            raise PlyError("truncated PLY header (missing end_header)")
        if len(raw) > MAX_HEADER_LINE_BYTES:
            raise PlyError("PLY header line is too long")
        header_bytes += len(raw)
        if header_bytes > MAX_HEADER_BYTES:
            raise PlyError("PLY header is too large")
        try:
            words = raw.decode("ascii").strip().split()
        except UnicodeDecodeError as exc:
            raise PlyError("PLY header must be ASCII") from exc
        if not words or words[0] in ("comment", "obj_info"):
            continue
        if words[0] == "end_header":
            if len(words) != 1:
                raise PlyError("malformed end_header directive")
            break
        if words[0] == "format":
            if mode is not None or len(words) != 3 or words[2] != "1.0":
                raise PlyError("expected one PLY format declaration with version 1.0")
            if words[1] not in ("ascii", "binary_little_endian", "binary_big_endian"):
                raise PlyError("supported PLY formats are ASCII, binary_little_endian and binary_big_endian")
            mode = words[1]
        elif words[0] == "element":
            if len(words) != 3:
                raise PlyError("malformed element declaration")
            if mode is None:
                raise PlyError("format declaration must precede elements")
            try:
                count = int(words[2], 10)
            except ValueError as exc:
                raise PlyError("invalid element count") from exc
            if count < 0 or count > MAX_VERTICES + MAX_FACES:
                raise PlyError("element count is outside the safety limit")
            current = {"name": words[1], "count": count, "properties": []}
            elements.append(current)
        elif words[0] == "property":
            if current is None:
                raise PlyError("property appears before an element")
            if len(words) == 3:
                kind, name = "scalar", words[2]
                value_type = words[1]
                if value_type not in TYPES:
                    raise PlyError(f"unsupported PLY scalar type: {value_type}")
                prop = (kind, name, value_type, None)
            elif len(words) == 5 and words[1] == "list":
                count_type, value_type, name = words[2], words[3], words[4]
                if count_type not in TYPES or not TYPES[count_type][1]:
                    raise PlyError("PLY list count type must be an integer")
                if value_type not in TYPES:
                    raise PlyError(f"unsupported PLY list value type: {value_type}")
                prop = ("list", name, value_type, count_type)
            else:
                raise PlyError("malformed property declaration")
            if any(old[1] == prop[1] for old in current["properties"]):
                raise PlyError(f"duplicate property name: {prop[1]}")
            if len(current["properties"]) >= 1024:
                raise PlyError("too many properties in one element")
            current["properties"].append(prop)
        else:
            raise PlyError(f"unsupported PLY header directive: {words[0]}")
    else:
        raise PlyError("PLY header is too long")
    if mode is None:
        raise PlyError("missing PLY format declaration")
    vertex_elements = [e for e in elements if e["name"] == "vertex"]
    face_elements = [e for e in elements if e["name"] == "face"]
    if len(vertex_elements) != 1 or len(face_elements) != 1:
        raise PlyError("PLY must contain exactly one vertex and one face element")
    if sum(element["count"] for element in elements) > MAX_TOTAL_RECORDS:
        raise PlyError("total element count is outside the safety limit")
    if vertex_elements[0]["count"] > MAX_VERTICES or face_elements[0]["count"] > MAX_FACES:
        raise PlyError("vertex or face count is outside the safety limit")
    names = [p[1] for p in vertex_elements[0]["properties"]]
    if any(axis not in names for axis in ("x", "y", "z")):
        raise PlyError("vertex element needs scalar x, y and z properties")
    if any(next(p for p in vertex_elements[0]["properties"] if p[1] == axis)[0] != "scalar"
           for axis in ("x", "y", "z")):
        raise PlyError("vertex x, y and z must be scalar properties")
    face_props = face_elements[0]["properties"]
    index_props = [p for p in face_props if p[1] in ("vertex_indices", "vertex_index")]
    if len(index_props) != 1 or index_props[0][0] != "list":
        raise PlyError("face element needs one vertex_indices list property")
    return mode, elements


def _ascii_scalar(token, kind):
    code, integer = TYPES[kind]
    try:
        value = int(token, 10) if integer else float(token)
    except (ValueError, OverflowError) as exc:
        raise PlyError(f"invalid {kind} value in PLY data") from exc
    if integer and not INT_RANGES[code][0] <= value <= INT_RANGES[code][1]:
        raise PlyError(f"{kind} value is out of range")
    if not integer:
        if code == "f":
            try:
                value = struct.unpack("<f", struct.pack("<f", value))[0]
            except (OverflowError, struct.error) as exc:
                raise PlyError("float32 value is outside its representable range") from exc
        if not math.isfinite(value):
            raise PlyError("non-finite floating-point value in PLY data")
    return value


def _binary_scalar(stream, kind, endian="<"):
    code, _ = TYPES[kind]
    size = struct.calcsize(endian + code)
    raw = stream.read(size)
    if len(raw) != size:
        raise PlyError("truncated binary PLY data")
    value = struct.unpack(endian + code, raw)[0]
    if isinstance(value, float) and not math.isfinite(value):
        raise PlyError("non-finite floating-point value in PLY data")
    return value


def _read_row_ascii(stream, element):
    raw = stream.readline(MAX_ASCII_ROW_BYTES + 1)
    if not raw:
        raise PlyError("truncated ASCII PLY data")
    if len(raw) > MAX_ASCII_ROW_BYTES:
        raise PlyError("ASCII PLY row is too long")
    try:
        tokens = raw.decode("ascii").split()
    except UnicodeDecodeError as exc:
        raise PlyError("ASCII PLY data contains non-ASCII bytes") from exc
    cursor = 0
    row = {}
    for form, name, value_type, count_type in element["properties"]:
        if form == "scalar":
            if cursor >= len(tokens):
                raise PlyError("short ASCII PLY row")
            row[name] = _ascii_scalar(tokens[cursor], value_type)
            cursor += 1
        else:
            if cursor >= len(tokens):
                raise PlyError("short ASCII PLY list")
            count = _ascii_scalar(tokens[cursor], count_type)
            cursor += 1
            if count < 0 or count > MAX_POLYGON_SIZE:
                raise PlyError("PLY list count is outside the safety limit")
            if cursor + count > len(tokens):
                raise PlyError("short ASCII PLY list values")
            row[name] = [_ascii_scalar(token, value_type)
                         for token in tokens[cursor:cursor + count]]
            cursor += count
    if cursor != len(tokens):
        raise PlyError("extra values at end of ASCII PLY row")
    return row


def _read_row_binary(stream, element, endian="<"):
    row = {}
    for form, name, value_type, count_type in element["properties"]:
        if form == "scalar":
            row[name] = _binary_scalar(stream, value_type, endian)
        else:
            count = _binary_scalar(stream, count_type, endian)
            if count < 0 or count > MAX_POLYGON_SIZE:
                raise PlyError("PLY list count is outside the safety limit")
            row[name] = [_binary_scalar(stream, value_type, endian) for _ in range(count)]
    return row


def ignored_attribute_info(elements):
    """Describe common PLY normals and UV fields that .rt triangle rows cannot carry."""
    normal_names = {"nx", "ny", "nz", "normal_x", "normal_y", "normal_z",
                    "normalx", "normaly", "normalz", "normal", "normals"}
    color_names = {"red", "green", "blue", "alpha", "r", "g", "b", "a",
                   "diffuse_red", "diffuse_green", "diffuse_blue", "diffuse_alpha"}
    uv_names = {"uv", "uvs", "texcoord", "texcoords", "texture_coordinate",
                "texture_coordinates", "texturecoordinate", "texturecoordinates"}
    u_names = {"u", "s", "texture_u", "texture_s", "texcoord_u", "texcoord_s"}
    v_names = {"v", "t", "texture_v", "texture_t", "texcoord_v", "texcoord_t"}
    normals, colors, uvs = [], [], []
    for element in elements:
        properties = [(prop[1].casefold(), prop[1]) for prop in element["properties"]]
        lowered = {name: original for name, original in properties}
        if element["name"] == "vertex":
            normals.extend(original for name, original in properties if name in normal_names)
            colors.extend(original for name, original in properties if name in color_names)
            uvs.extend(original for name, original in properties if name in uv_names)
            if any(name in lowered for name in u_names) and any(name in lowered for name in v_names):
                uvs.extend(original for name, original in properties if name in u_names or name in v_names)
        if element["name"] == "face":
            uvs.extend(original for name, original in properties if name in uv_names)
    # Keep declaration order and suppress duplicate aliases across elements.
    normals = list(dict.fromkeys(normals))
    colors = list(dict.fromkeys(colors))
    uvs = list(dict.fromkeys(uvs))
    messages = []
    if normals:
        messages.append("PLY vertex normal properties were ignored by .rt triangle output: " +
                        ", ".join(normals) + "; triangles use geometric face normals.")
    if colors:
        messages.append("PLY vertex color properties were ignored by .rt triangle output: " +
                        ", ".join(colors) + "; output uses one uniform material color.")
    if uvs:
        messages.append("PLY UV/texture-coordinate properties were ignored by .rt triangle output: " +
                        ", ".join(uvs) + "; source texture mapping is not preserved.")
    return messages


def _find_property_group(element, groups):
    props = {prop[1].casefold(): prop for prop in element["properties"]}
    for group in groups:
        if all(name in props and props[name][0] == "scalar" for name in group):
            return tuple(props[name][1] for name in group)
    return None


def _find_face_uv_property(element):
    names = {"uv", "uvs", "texcoord", "texcoords", "texture_coordinate",
             "texture_coordinates", "texturecoordinate", "texturecoordinates"}
    matches = [prop[1] for prop in element["properties"]
               if prop[1].casefold() in names and prop[0] == "list"]
    if len(matches) > 1:
        raise PlyError("face element has multiple UV list properties")
    return matches[0] if matches else None


def load_ply(path):
    """Return (vertices, polygons, diagnostics, named vertex/face attributes)."""
    try:
        with Path(path).open("rb") as stream:
            mode, elements = _header(stream)
            ignored = ignored_attribute_info(elements)
            vertices, polygons = [], []
            vertex_element = next(e for e in elements if e["name"] == "vertex")
            face_element = next(e for e in elements if e["name"] == "face")
            normal_props = _find_property_group(vertex_element, (
                ("nx", "ny", "nz"), ("normal_x", "normal_y", "normal_z"),
                ("normalx", "normaly", "normalz")))
            uv_props = _find_property_group(vertex_element, (
                ("u", "v"), ("s", "t"), ("texture_u", "texture_v"),
                ("texture_s", "texture_t"), ("texcoord_u", "texcoord_v"),
                ("texcoord_s", "texcoord_t")))
            face_uv_prop = _find_face_uv_property(face_element)
            attributes = {"normal_names": normal_props, "normals": [],
                          "uv_names": uv_props, "uvs": [],
                          "face_uv_name": face_uv_prop, "face_uvs": []}
            face_indices = 0
            total_scalars = 0
            total_list_items = 0
            reader = (_read_row_ascii if mode == "ascii" else
                      lambda source, element: _read_row_binary(
                          source, element, ">" if mode == "binary_big_endian" else "<"))
            for element in elements:
                for _ in range(element["count"]):
                    row = reader(stream, element)
                    for form, name, _value_type, _count_type in element["properties"]:
                        if form == "scalar":
                            total_scalars += 1
                        else:
                            total_list_items += len(row[name])
                    if total_scalars > MAX_TOTAL_SCALARS or total_list_items > MAX_TOTAL_LIST_ITEMS:
                        raise PlyError("total PLY property data is outside the safety limit")
                    if element["name"] == "vertex":
                        vertices.append((float(row["x"]), float(row["y"]), float(row["z"])))
                        if normal_props:
                            attributes["normals"].append(tuple(float(row[name]) for name in normal_props))
                        if uv_props:
                            attributes["uvs"].append(tuple(float(row[name]) for name in uv_props))
                    elif element["name"] == "face":
                        indices = row.get("vertex_indices", row.get("vertex_index"))
                        if indices is None or len(indices) < 3:
                            raise PlyError("each face needs at least three vertex indices")
                        # Some exporters close polygon rings by repeating the
                        # first index once. PLY faces are otherwise treated as
                        # open index loops, so discard only that terminal copy.
                        if len(indices) > 3 and indices[-1] == indices[0]:
                            indices = indices[:-1]
                            closed = True
                        else:
                            closed = False
                        if len(indices) < 3:
                            raise PlyError("face has fewer than three distinct corners")
                        face_indices += len(indices)
                        if face_indices > MAX_FACE_INDICES:
                            raise PlyError("total face index count is outside the safety limit")
                        if any(not isinstance(index, int) for index in indices):
                            raise PlyError("face indices must use an integer PLY type")
                        polygons.append(indices)
                        if face_uv_prop:
                            face_uv = row[face_uv_prop]
                            expected = len(indices) * 2
                            if closed and len(face_uv) == expected + 2:
                                face_uv = face_uv[:-2]
                            if len(face_uv) != expected:
                                raise PlyError("face UV list must contain one u,v pair per face index")
                            attributes["face_uvs"].append(tuple(float(q) for q in face_uv))
            if not vertices or not polygons:
                raise PlyError("PLY needs at least one vertex and one face")
            for polygon in polygons:
                if len(polygon) > MAX_POLYGON_SIZE:
                    raise PlyError("polygon is outside the safety limit")
                if any(index < 0 or index >= len(vertices) for index in polygon):
                    raise PlyError("face index is outside the vertex array")
                if len(set(polygon)) != len(polygon):
                    raise PlyError("face contains duplicate vertex indices")
            if mode == "ascii":
                if any(line.strip() for line in stream):
                    raise PlyError("extra data after final ASCII PLY element")
            elif stream.read(1):
                raise PlyError("extra bytes after final binary PLY element")
    except OSError as exc:
        raise PlyError(f"cannot read {path}: {exc}") from exc
    return vertices, polygons, ignored, attributes


def _sub(a, b):
    return tuple(a[i] - b[i] for i in range(3))


def _cross(a, b):
    return (a[1]*b[2] - a[2]*b[1],
            a[2]*b[0] - a[0]*b[2],
            a[0]*b[1] - a[1]*b[0])


def _dot(a, b):
    return sum(a[i]*b[i] for i in range(3))


def _triangulate(points):
    """Fan-triangulate a strictly convex planar polygon, rejecting bad geometry."""
    if len(points) < 3:
        raise PlyError("face has fewer than three vertices")
    p0 = points[0]
    relative = [_sub(p, p0) for p in points]
    if any(not all(math.isfinite(q) for q in p) for p in relative):
        raise PlyError("face coordinate differences overflow")
    extent = max(abs(q) for p in relative for q in p)
    if not math.isfinite(extent) or extent == 0:
        raise PlyError("face has zero extent")
    r = [tuple(q / extent for q in p) for p in relative]
    normal = [0.0, 0.0, 0.0]
    for a, b in zip(r, r[1:] + r[:1]):
        normal[0] += (a[1] - b[1]) * (a[2] + b[2])
        normal[1] += (a[2] - b[2]) * (a[0] + b[0])
        normal[2] += (a[0] - b[0]) * (a[1] + b[1])
    if not all(math.isfinite(q) for q in normal):
        raise PlyError("face normal is non-finite")
    nlen = math.sqrt(_dot(normal, normal))
    if not math.isfinite(nlen) or nlen <= 1e-12:
        raise PlyError("face is degenerate")
    n = tuple(q / nlen for q in normal)
    if any(abs(_dot(p, n)) > 1e-7 for p in r):
        raise PlyError("non-planar polygon cannot be converted safely")
    axis = max(range(3), key=lambda i: abs(n[i]))
    axes = [i for i in range(3) if i != axis]
    projected = [(p[axes[0]], p[axes[1]]) for p in r]
    def turn(ia, ib, ic):
        a, b, c = projected[ia], projected[ib], projected[ic]
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])

    # Check the actual convex hull and input order. A local-turn-only test
    # accepts some self-intersecting star polygons, whose fan overlaps itself.
    order = sorted(range(len(projected)), key=lambda i: projected[i])
    if any(projected[order[i]] == projected[order[i-1]] for i in range(1, len(order))):
        raise PlyError("polygon has duplicate projected vertices")
    lower, upper = [], []
    for index in order:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], index) <= 1e-10:
            lower.pop()
        lower.append(index)
    for index in reversed(order):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], index) <= 1e-10:
            upper.pop()
        upper.append(index)
    hull = lower[:-1] + upper[:-1]
    if len(hull) != len(projected):
        raise PlyError("polygon is concave or has a collinear corner")
    hull_position = {index: pos for pos, index in enumerate(hull)}
    sequence = [hull_position[i] for i in range(len(projected))]
    steps = [(sequence[(i+1) % len(sequence)] - sequence[i]) % len(sequence)
             for i in range(len(sequence))]
    if not (all(step == 1 for step in steps) or all(step == len(sequence)-1 for step in steps)):
        raise PlyError("polygon is self-intersecting or not in convex boundary order")
    result = []
    for i in range(1, len(points) - 1):
        cr = _cross(_sub(points[i], points[0]), _sub(points[i+1], points[0]))
        area2 = _dot(cr, cr)
        if not all(math.isfinite(q) for q in cr) or not math.isfinite(area2) or area2 == 0:
            raise PlyError("triangulation produced a degenerate or non-finite triangle")
        result.append((points[0], points[i], points[i+1]))
    return result


def convert(vertices, polygons, material, scale, translation):
    transformed = []
    for vertex in vertices:
        point = tuple(vertex[i] * scale + translation[i] for i in range(3))
        if not all(math.isfinite(q) for q in point):
            raise PlyError("scale/translation produced a non-finite vertex")
        transformed.append(point)
    triangles = []
    for polygon in polygons:
        points = [transformed[index] for index in polygon]
        triangles.extend(_triangulate(points))
    if not triangles:
        raise PlyError("mesh has no triangles")
    return triangles


def _fmt(value):
    return format(value, ".17g")


def shape_lines(triangles, material):
    lines = []
    for a, b, c in triangles:
        u, v = _sub(b, a), _sub(c, a)
        values = (*a, *u, *v)
        if not all(math.isfinite(q) for q in values):
            raise PlyError("triangle coordinates overflow while writing .rt")
        lines.append("triangle " + material + " " + " ".join(_fmt(q) for q in values))
    return lines


def obj_text(vertices, polygons, attributes, scale, translation):
    """Write validated geometry and supported PLY normal/UV attributes as OBJ."""
    transformed = [tuple(vertices[i][axis] * scale + translation[axis] for axis in range(3))
                   for i in range(len(vertices))]
    if any(not math.isfinite(q) for point in transformed for q in point):
        raise PlyError("scale/translation produced a non-finite OBJ vertex")
    has_normals = bool(attributes["normal_names"])
    has_vertex_uvs = bool(attributes["uv_names"])
    has_face_uvs = bool(attributes["face_uv_name"])
    lines = ["# Converted from PLY; indices preserve source winding."]
    lines.extend("v " + " ".join(_fmt(q) for q in point) for point in transformed)
    if has_vertex_uvs and not has_face_uvs:
        lines.extend("vt " + " ".join(_fmt(q) for q in uv) for uv in attributes["uvs"])
    elif has_face_uvs:
        lines.extend("vt " + _fmt(u) + " " + _fmt(v)
                     for face in attributes["face_uvs"] for u, v in zip(face[::2], face[1::2]))
    if has_normals:
        lines.extend("vn " + " ".join(_fmt(q) for q in normal) for normal in attributes["normals"])
    face_uv_offset = 1
    for face_index, polygon in enumerate(polygons):
        refs = []
        for vertex_index in polygon:
            vref = vertex_index + 1
            if has_face_uvs:
                tref = face_uv_offset
                face_uv_offset += 1
            elif has_vertex_uvs:
                tref = vref
            else:
                tref = None
            nref = vref if has_normals else None
            if tref is not None and nref is not None:
                refs.append(f"{vref}/{tref}/{nref}")
            elif tref is not None:
                refs.append(f"{vref}/{tref}")
            elif nref is not None:
                refs.append(f"{vref}//{nref}")
            else:
                refs.append(str(vref))
        lines.append("f " + " ".join(refs))
    return "\n".join(lines) + "\n"


def dxr_precision_info(triangles):
    """Warn when conversion to DXR's float32 vertex buffers can distort a face."""
    lost = False
    worst_relative_error = 0.0
    for triangle in triangles:
        try:
            rounded = [tuple(struct.unpack("<f", struct.pack("<f", q))[0] for q in p)
                       for p in triangle]
        except (OverflowError, struct.error):
            return ["transformed coordinates exceed DXR's finite float32 vertex range."]
        if not all(math.isfinite(q) for p in rounded for q in p):
            return ["transformed coordinates exceed DXR's finite float32 vertex range."]
        original_extent = max(abs(q) for a, b in ((triangle[0], triangle[1]),
                                                   (triangle[0], triangle[2]),
                                                   (triangle[1], triangle[2]))
                              for q in _sub(a, b))
        error = max(abs(triangle[i][axis] - rounded[i][axis])
                    for i in range(3) for axis in range(3))
        if original_extent > 0:
            worst_relative_error = max(worst_relative_error, error / original_extent)
        u, v = _sub(rounded[1], rounded[0]), _sub(rounded[2], rounded[0])
        if not any(q != 0 for q in _cross(u, v)):
            lost = True
    messages = []
    if lost:
        messages.append("one or more triangles collapse after DXR float32 vertex conversion.")
    if worst_relative_error > 1e-3:
        messages.append(f"DXR float32 vertex rounding reaches {worst_relative_error:.3g} of a triangle extent.")
    return messages


def scene_text(triangles, material, color, width, height):
    points = [p for triangle in triangles for p in triangle]
    lo = tuple(min(p[i] for p in points) for i in range(3))
    hi = tuple(max(p[i] for p in points) for i in range(3))
    center = tuple(lo[i] * .5 + hi[i] * .5 for i in range(3))
    span = max(hi[i] - lo[i] for i in range(3))
    if not math.isfinite(span) or span <= 0:
        raise PlyError("mesh bounds have zero or non-finite extent")
    distance = 3.5 * span
    eye = (center[0], center[1] + .12 * distance, center[2] + distance)
    fov = 38.0
    light_name = "ply_to_rt_key"
    while material == light_name:
        light_name += "_light"
    light_width, light_depth = 1.6 * span, 1.25 * span
    light_corner = (center[0] - .8*span,
                    hi[1] + 1.25*span,
                    center[2] - .625*span)
    if not all(math.isfinite(q) for q in (*center, *eye, distance, light_width,
                                           light_depth, *light_corner)):
        raise PlyError("mesh bounds are too large for an auto-camera scene")
    camera_offset = eye[2] - center[2]
    if camera_offset <= 0 or camera_offset > 2*distance:
        raise PlyError("auto-camera offset is lost at this coordinate magnitude; use --translate to move the mesh closer to the origin or use --shapes-only")
    lines = [f"size {width} {height}",
             "camera " + " ".join(_fmt(q) for q in (*eye, *center, 0.0, 1.0, 0.0, fov)),
             f"material {material} diffuse " + " ".join(_fmt(q) for q in color),
             f"material {light_name} light 12 11 9",
             f"quad {light_name} " + " ".join(_fmt(q) for q in
                 (*light_corner, light_width, 0.0, 0.0, 0.0, 0.0, light_depth))]
    lines.extend(shape_lines(triangles, material))
    return "\n".join(lines) + "\n"


def write_output(path, content, force=False):
    """Commit a complete output atomically, refusing to replace a file by default."""
    destination = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", delete=False,
                                         dir=destination.parent, prefix=f".{destination.name}.",
                                         suffix=".tmp") as stream:
            temporary = Path(stream.name)
            stream.write(content)
        if force:
            os.replace(temporary, destination)
        else:
            # A same-directory hard link is atomic and fails if the destination
            # was created by someone else after the earlier existence check.
            os.link(temporary, destination)
            temporary.unlink()
    except FileExistsError as exc:
        raise PlyError(f"output already exists: {destination} (use --force to replace it)") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="input .ply mesh")
    parser.add_argument("output", help="output .rt file, or - for stdout")
    parser.add_argument("--material", default="ply_mesh", help="material name used by emitted triangles")
    parser.add_argument("--color", nargs=3, type=float, metavar=("R", "G", "B"), default=(0.68, 0.72, 0.78),
                        help="diffuse color for auto-camera scenes (default: 0.68 0.72 0.78)")
    parser.add_argument("--scale", type=float, default=1.0, help="positive uniform scale")
    parser.add_argument("--translate", nargs=3, type=float, metavar=("X", "Y", "Z"), default=(0.0, 0.0, 0.0),
                        help="translation applied after uniform scale")
    parser.add_argument("--size", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"), default=(640, 400),
                        help="auto-camera scene resolution (default: 640 400)")
    parser.add_argument("--shapes-only", action="store_true",
                        help="write only triangle rows; default writes a complete auto-camera scene")
    parser.add_argument("--format", choices=("rt", "obj"), default="rt",
                        help="output format; OBJ preserves recognized vertex normals and UVs")
    parser.add_argument("--force", action="store_true", help="replace an existing output file")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", args.material):
        parser.error("--material must be a single .rt identifier")
    if not math.isfinite(args.scale) or args.scale <= 0:
        parser.error("--scale must be finite and positive")
    if not all(math.isfinite(q) for q in (*args.translate, *args.color)):
        parser.error("color and translation values must be finite")
    if any(q < 0 or q > 1 for q in args.color):
        parser.error("--color components must be in [0,1]")
    width, height = args.size
    if width < 1 or height < 1 or width > 16384 or height > 16384:
        parser.error("--size values must be in [1,16384]")
    if args.output == "-" and args.force:
        parser.error("--force is only meaningful when output is a file")
    if args.format == "obj" and args.shapes_only:
        parser.error("--shapes-only applies only to .rt output")
    source_path = Path(args.input).resolve()
    output_path = Path(args.output).resolve() if args.output != "-" else None
    if output_path is not None and source_path == output_path:
        parser.error("output must not overwrite the input PLY")
    if output_path is not None and output_path.exists() and not args.force:
        parser.error(f"output already exists: {output_path} (use --force to replace it)")
    try:
        vertices, polygons, ignored, attributes = load_ply(args.input)
        triangles = convert(vertices, polygons, args.material, args.scale, args.translate)
        if args.format == "obj":
            if any("normal" in message for message in ignored) and not attributes["normal_names"]:
                raise PlyError("OBJ export requires a complete supported vertex normal triplet (nx/ny/nz, normal_x/y/z or normalx/y/z)")
            if any("UV/texture-coordinate" in message for message in ignored) and \
                    not attributes["uv_names"] and not attributes["face_uv_name"]:
                raise PlyError("OBJ export requires a supported complete vertex UV pair or face texcoord list")
            if attributes["face_uv_name"] and attributes["uv_names"]:
                # Face UVs are emitted as per-corner coordinates and take precedence.
                ignored = [message for message in ignored if "UV/texture-coordinate" not in message]
            if attributes["normal_names"]:
                ignored = [message for message in ignored if "vertex normal properties" not in message]
            if attributes["uv_names"] or attributes["face_uv_name"]:
                ignored = [message for message in ignored if "UV/texture-coordinate" not in message]
            output = obj_text(vertices, polygons, attributes, args.scale, args.translate)
            if args.output != "-" and Path(args.output).suffix.casefold() != ".obj":
                print("ply_to_rt: info: --format obj writes OBJ syntax; use an .obj output filename", file=sys.stderr)
        else:
            ignored.extend(dxr_precision_info(triangles))
            output = "\n".join(shape_lines(triangles, args.material)) + "\n" if args.shapes_only else \
                     scene_text(triangles, args.material, args.color, width, height)
        if args.output == "-":
            sys.stdout.write(output)
        else:
            write_output(args.output, output, args.force)
        for message in ignored:
            print(f"ply_to_rt: info: {message}", file=sys.stderr)
    except (OSError, PlyError) as exc:
        print(f"ply_to_rt: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
