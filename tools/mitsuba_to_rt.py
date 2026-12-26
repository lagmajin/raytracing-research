"""Convert a deliberately strict, documented subset of Mitsuba 3 XML to .rt."""
import argparse
import math
import os
import re
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET


def fail(message):
    raise ValueError(message)


def attrs(node, allowed, required=()):
    extra = set(node.attrib) - set(allowed)
    missing = set(required) - set(node.attrib)
    if extra or missing:
        fail(f"<{node.tag}> unexpected attributes {sorted(extra)} or missing {sorted(missing)}")


def finite(value):
    try:
        result = float(value)
    except ValueError:
        fail(f"invalid number: {value!r}")
    if not math.isfinite(result):
        fail("non-finite number")
    return result


def vector(value):
    values = value.replace(",", " ").split()
    if len(values) != 3:
        fail(f"expected three coordinates: {value!r}")
    return [finite(v) for v in values]


def rgb(node):
    attrs(node, ("name", "value"), ("value",))
    if node.tag == "rgb":
        vals = [finite(v) for v in node.attrib["value"].replace(",", " ").split()]
        if len(vals) == 1:
            vals *= 3
        if len(vals) != 3:
            fail("rgb needs one or three values")
    elif node.tag == "float":
        vals = [finite(node.attrib["value"])] * 3
    else:
        fail(f"unsupported color element {node.tag}")
    if min(vals) < 0:
        fail("negative color")
    return vals


def one(children, tag, name=None, required=False):
    matches = [c for c in children if c.tag == tag and (name is None or c.get("name") == name)]
    if len(matches) > 1 or (required and not matches):
        fail(f"expected {'one' if required else 'at most one'} {tag} {name or ''}")
    return matches[0] if matches else None


def identity():
    return [[float(i == j) for j in range(4)] for i in range(4)]


def multiply(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def transform(node):
    if node is None:
        return identity()
    attrs(node, ("name",), ("name",))
    if node.get("name") != "to_world":
        fail("only to_world transforms are supported")
    result = identity()
    for item in node:
        m = identity()
        if item.tag in ("translate", "scale"):
            attrs(item, ("value", "x", "y", "z"))
            if "value" in item.attrib:
                if len(item.attrib) != 1:
                    fail("cannot mix value and axis attributes")
                v = [finite(item.get("value"))] * 3
            else:
                default = 0 if item.tag == "translate" else 1
                v = [finite(item.get(axis, str(default))) for axis in "xyz"]
            for i in range(3):
                m[i][3 if item.tag == "translate" else i] = v[i]
        elif item.tag == "rotate":
            attrs(item, ("x", "y", "z", "angle"), ("angle",))
            x, y, z = (finite(item.get(axis, "0")) for axis in "xyz")
            norm = math.sqrt(x*x+y*y+z*z)
            if norm == 0:
                fail("rotation axis must be nonzero")
            x, y, z = x/norm, y/norm, z/norm
            a = math.radians(finite(item.get("angle")))
            c, s, t = math.cos(a), math.sin(a), 1-math.cos(a)
            m[:3] = [[t*x*x+c, t*x*y-s*z, t*x*z+s*y, 0],
                     [t*x*y+s*z, t*y*y+c, t*y*z-s*x, 0],
                     [t*x*z-s*y, t*y*z+s*x, t*z*z+c, 0]]
        elif item.tag == "matrix":
            attrs(item, ("value",), ("value",))
            vals = [finite(v) for v in item.get("value").replace(",", " ").split()]
            if len(vals) != 16 or vals[12:] != [0, 0, 0, 1]:
                fail("matrix must have 16 row-major affine values")
            m = [vals[i:i+4] for i in range(0, 16, 4)]
        else:
            fail(f"unsupported transform {item.tag}")
        if list(item):
            fail("nested transform operation")
        result = multiply(m, result)
    if not all(math.isfinite(x) for row in result for x in row):
        fail("transform overflow")
    return result


def point(m, p, w=1):
    return [sum(m[i][j]*p[j] for j in range(3)) + m[i][3]*w for i in range(3)]


def fmt(vals):
    if not all(math.isfinite(v) for v in vals):
        fail("non-finite converted geometry")
    return " ".join(format(v, ".17g") for v in vals)


def check_children(node, allowed):
    for child in node:
        if child.tag not in allowed:
            fail(f"unsupported <{child.tag}> in <{node.tag}>")


def material(node):
    attrs(node, ("type", "id"), ("type",))
    if node.get("type") == "twosided":
        if len(node) != 1 or node[0].tag != "bsdf" or node[0].get("type") != "diffuse":
            fail("twosided supports exactly one nested diffuse BSDF")
        return material(node[0])
    if node.get("type") != "diffuse":
        fail(f"unsupported BSDF: {node.get('type')}")
    check_children(node, ("rgb", "float"))
    if len(node) > 1 or (len(node) and node[0].get("name") != "reflectance"):
        fail("diffuse accepts only a reflectance color")
    color = rgb(node[0]) if len(node) else [.5, .5, .5]
    if max(color) > 1:
        fail("diffuse reflectance exceeds 1")
    return "diffuse", color


def convert(source, output):
    data = source.read_bytes()
    if len(data) > 16*1024*1024:
        fail("XML exceeds 16 MiB")
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        fail("DTD and entities are unsupported")
    root = ET.fromstring(data)
    if root.tag != "scene":
        fail("expected scene root")
    for node in root.iter():
        if (node.text and node.text.strip()) or (node.tail and node.tail.strip()):
            fail("unexpected XML text")
        if node.tag in ("float", "integer", "string", "rgb", "point", "lookat", "ref") and len(node):
            fail(f"unexpected children in <{node.tag}>")
    attrs(root, ("version",))
    check_children(root, ("integrator", "sensor", "bsdf", "shape", "emitter"))
    integrator = one(root, "integrator")
    if integrator is not None:
        attrs(integrator, ("type",), ("type",))
        if integrator.get("type") != "path":
            fail("only path integrator is supported")
        seen_parameters = set()
        for parameter in integrator:
            attrs(parameter, ("name", "value"), ("name", "value"))
            name = parameter.get("name")
            if parameter.tag != "integer" or name not in ("max_depth", "rr_depth") or name in seen_parameters:
                fail("unsupported or duplicate path integrator parameter")
            seen_parameters.add(name)
            try:
                value = int(parameter.get("value"))
            except ValueError:
                fail("invalid path integrator depth")
            if not ((name == "max_depth" and (value == -1 or 1 <= value <= 2147483647)) or
                    (name == "rr_depth" and 0 <= value <= 2147483647)):
                fail("path integrator depth out of range")
    sensor = one(root, "sensor", required=True)
    attrs(sensor, ("type",), ("type",))
    if sensor.get("type") != "perspective":
        fail("only perspective sensor is supported")
    check_children(sensor, ("transform", "float", "string", "film", "sampler"))
    tr = one(sensor, "transform", "to_world", True)
    attrs(tr, ("name",), ("name",))
    if len(tr) != 1 or tr[0].tag != "lookat":
        fail("sensor to_world must be a single lookat")
    look = tr[0]
    attrs(look, ("origin", "target", "up"), ("origin", "target", "up"))
    camera = vector(look.get("origin")) + vector(look.get("target")) + vector(look.get("up"))
    direction = [camera[3+i]-camera[i] for i in range(3)]
    up = camera[6:9]
    cross = [direction[1]*up[2]-direction[2]*up[1],
             direction[2]*up[0]-direction[0]*up[2],
             direction[0]*up[1]-direction[1]*up[0]]
    if not all(math.isfinite(v) for v in direction+cross) or not any(direction) or not any(cross):
        fail("lookat origin, target and up do not define a camera frame")
    fov = one(sensor, "float", "fov")
    focal = one(sensor, "string", "focal_length")
    if fov is not None and focal is not None:
        fail("fov and focal_length cannot be combined")
    if fov is not None:
        attrs(fov, ("name", "value"), ("name", "value"))
        angle = finite(fov.get("value"))
        if not 0 < angle < 179:
            fail("invalid fov")
    elif focal is not None:
        attrs(focal, ("name", "value"), ("name", "value"))
        match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]*)?|\.[0-9]+)\s*mm\s*", focal.get("value"))
        if match is None or finite(match.group(1)) <= 0:
            fail("focal_length requires a positive millimeter value")
        focal_mm = finite(match.group(1))
        angle = 0
    else:
        # Mitsuba's perspective sensor defaults to a 50 mm focal length.
        focal_mm, angle = 50., 0
    axis = one(sensor, "string", "fov_axis")
    axis_value = "x"
    if axis is not None:
        attrs(axis, ("name", "value"), ("name", "value"))
        axis_value = axis.get("value")
        if axis_value not in ("x", "y", "diagonal", "smaller", "larger"):
            fail("unsupported fov_axis")
        if fov is None:
            fail("fov_axis cannot be combined with focal_length")
    for child in sensor:
        if child.tag in ("float", "string") and child not in (fov, focal, axis):
            fail(f"unsupported sensor parameter {child.get('name')}")
        if child.tag == "transform" and child is not tr:
            fail("multiple or unsupported sensor transforms")
    film = one(sensor, "film", required=True)
    attrs(film, ("type",), ("type",))
    if film.get("type") != "hdrfilm":
        fail("only hdrfilm is supported")
    check_children(film, ("integer", "rfilter"))
    if one(film, "rfilter") is None:
        fail("explicit box reconstruction filter is required")
    width = one(film, "integer", "width", True)
    height = one(film, "integer", "height", True)
    for item in (width, height):
        attrs(item, ("name", "value"), ("name", "value"))
    try:
        w, h = int(width.get("value")), int(height.get("value"))
    except ValueError:
        fail("invalid film size")
    if not 1 <= w <= 16384 or not 1 <= h <= 16384:
        fail("film size out of range")
    if fov is None:
        angle = math.degrees(2*math.atan(math.hypot(36, 24)*w/(2*focal_mm*math.hypot(w, h))))
    if axis_value == "y" or (axis_value == "smaller" and w > h) or (axis_value == "larger" and w < h):
        angle = math.degrees(2*math.atan(math.tan(math.radians(angle)/2)*w/h))
    elif axis_value == "diagonal":
        angle = math.degrees(2*math.atan(math.tan(math.radians(angle)/2)*w/math.hypot(w, h)))
    if not 0 < angle < 179:
        fail("converted horizontal fov must be less than 179 degrees")
    for child in film:
        if child.tag == "integer" and child not in (width, height):
            fail("unsupported film parameter")
        if child.tag == "rfilter":
            attrs(child, ("type",), ("type",))
            if child.get("type") != "box" or len(child):
                fail("only box reconstruction filter is supported")
    if len([c for c in film if c.tag == "rfilter"]) > 1:
        fail("multiple reconstruction filters")
    sampler = one(sensor, "sampler")
    if sampler is not None:
        attrs(sampler, ("type",), ("type",))
        if sampler.get("type") != "independent":
            fail("only independent sampler is supported")
        count = one(sampler, "integer", "sample_count")
        if len(sampler) != (1 if count is not None else 0):
            fail("unsupported independent sampler parameter")
        if count is not None:
            attrs(count, ("name", "value"), ("name", "value"))
            try:
                samples = int(count.get("value"))
            except ValueError:
                fail("invalid sample_count")
            if not 1 <= samples <= 2147483647:
                fail("sample_count out of range")
    shared = {}
    for bsdf in root.findall("bsdf"):
        name = bsdf.get("id")
        if not name or name in shared:
            fail("shared BSDF needs a unique id")
        shared[name] = material(bsdf)
    materials, shapes = [], []
    for index, shape in enumerate(root.findall("shape")):
        attrs(shape, ("type", "id"), ("type",))
        kind = shape.get("type")
        if kind not in ("sphere", "rectangle", "obj", "cube"):
            fail(f"unsupported shape: {kind}")
        check_children(shape, ("point", "float", "transform", "string", "bsdf", "ref", "emitter"))
        transforms = [c for c in shape if c.tag == "transform"]
        if len(transforms) > 1:
            fail("multiple shape transforms")
        m = transform(transforms[0] if transforms else None)
        named = f"xml_mat_{index}"
        bsdfs = [c for c in shape if c.tag in ("bsdf", "ref")]
        emit = one(shape, "emitter")
        if len(bsdfs) > 1 or (emit is not None and bsdfs):
            fail("shape must have one BSDF or one emitter")
        if emit is not None:
            attrs(emit, ("type",), ("type",))
            if emit.get("type") != "area" or len(emit) != 1 or emit[0].get("name") != "radiance":
                fail("only area emitters with constant radiance are supported")
            mat = "light", rgb(emit[0])
        elif bsdfs and bsdfs[0].tag == "ref":
            ref = bsdfs[0]
            attrs(ref, ("id", "name"), ("id",))
            if ref.get("name") not in (None, "bsdf") or list(ref) or ref.get("id") not in shared:
                fail("unknown or invalid BSDF reference")
            mat = shared[ref.get("id")]
        elif bsdfs:
            mat = material(bsdfs[0])
        else:
            mat = "diffuse", [.5, .5, .5]
        materials.append(f"material {named} {mat[0]} {fmt(mat[1])}")
        rest = [c for c in shape if c.tag not in ("transform", "bsdf", "ref", "emitter")]
        if kind == "sphere":
            center, radius = [0., 0., 0.], 1.
            for c in rest:
                if c.tag == "point" and c.get("name") == "center":
                    attrs(c, ("name", "x", "y", "z"), ("name",))
                    center = [finite(c.get(a, "0")) for a in "xyz"]
                elif c.tag == "float" and c.get("name") == "radius":
                    attrs(c, ("name", "value"), ("name", "value"))
                    radius = finite(c.get("value"))
                else:
                    fail("unsupported sphere parameter")
            if len({(c.tag, c.get("name")) for c in rest}) != len(rest):
                fail("duplicate sphere parameter")
            cols = [[m[i][j] for i in range(3)] for j in range(3)]
            lengths = [math.sqrt(sum(x*x for x in col)) for col in cols]
            if min(lengths) <= 0 or max(lengths)-min(lengths) > 1e-9*max(lengths) or any(abs(sum(cols[i][k]*cols[j][k] for k in range(3))) > 1e-9*max(lengths)**2 for i in range(3) for j in range(i)):
                fail("sphere transform must be uniformly scaled and orthogonal")
            if radius <= 0 or mat[0] == "light":
                fail("sphere radius must be positive and sphere emitters are unsupported")
            shapes.append(f"sphere {named} {fmt(point(m, center)+[radius*lengths[0]])}")
        elif kind == "cube":
            if rest:
                fail("unsupported cube parameter")
            # Mitsuba's cube occupies [-1,1]^3. Wind each face outwards.
            # Reflection reverses handedness; do not silently reverse emission.
            det = (m[0][0]*(m[1][1]*m[2][2]-m[1][2]*m[2][1])
                   - m[0][1]*(m[1][0]*m[2][2]-m[1][2]*m[2][0])
                   + m[0][2]*(m[1][0]*m[2][1]-m[1][1]*m[2][0]))
            if not math.isfinite(det) or det < 1e-15:
                fail("cube transform must be nonsingular and preserve handedness")
            faces = [([-1,-1,1], [2,0,0], [0,2,0]),
                     ([1,-1,-1], [-2,0,0], [0,2,0]),
                     ([1,-1,1], [0,0,-2], [0,2,0]),
                     ([-1,-1,-1], [0,0,2], [0,2,0]),
                     ([-1,1,1], [2,0,0], [0,0,-2]),
                     ([-1,-1,-1], [2,0,0], [0,0,2])]
            for p, u, v in faces:
                shapes.append(f"quad {named} {fmt(point(m,p)+point(m,u,0)+point(m,v,0))}")
        elif kind == "rectangle":
            if rest:
                fail("unsupported rectangle parameter")
            p = point(m, [-1., -1., 0.])
            u, v = point(m, [2., 0., 0.], 0), point(m, [0., 2., 0.], 0)
            cross = [u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]]
            if not any(cross):
                fail("degenerate rectangle")
            shapes.append(f"quad {named} {fmt(p+u+v)}")
        else:
            if len(rest) != 1 or rest[0].tag != "string" or rest[0].get("name") != "filename":
                fail("OBJ requires only a filename parameter")
            a = m
            det = (a[0][0]*(a[1][1]*a[2][2]-a[1][2]*a[2][1])
                   - a[0][1]*(a[1][0]*a[2][2]-a[1][2]*a[2][0])
                   + a[0][2]*(a[1][0]*a[2][1]-a[1][1]*a[2][0]))
            if not math.isfinite(det) or abs(det) < 1e-15:
                fail("singular OBJ transform")
            attrs(rest[0], ("name", "value"), ("name", "value"))
            filename = (source.parent / rest[0].get("value")).resolve()
            if not filename.is_file():
                fail(f"OBJ does not exist: {filename}")
            if filename == output or (output.exists() and os.path.samefile(filename, output)):
                fail("output must not overwrite an input OBJ")
            rel = os.path.relpath(filename, output.parent)
            if any(c.isspace() or c == "#" for c in rel):
                fail("OBJ path contains whitespace or #, unsupported by .rt")
            shapes.append(f"obj {named} {rel.replace(chr(92), '/')} {fmt(sum((row[:4] for row in m[:3]), []))}")
    if not shapes:
        fail("scene has no shapes")
    emitters = root.findall("emitter")
    if len(emitters) > 1:
        fail("multiple environment emitters")
    env = []
    if emitters:
        e = emitters[0]
        attrs(e, ("type",), ("type",))
        if e.get("type") != "constant" or len(e) != 1 or e[0].get("name") != "radiance":
            fail("only constant environment radiance is supported")
        env = ["env " + fmt(rgb(e[0]))]
    return "\n".join([f"size {w} {h}", f"camera {fmt(camera+[angle])}", *materials, *shapes, *env, ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    try:
        source, output = args.input.resolve(), args.output.resolve()
        if source == output or (output.exists() and os.path.samefile(source, output)):
            fail("input and output must differ")
        if output.exists() and not args.force:
            fail("output exists; pass --force to replace it")
        result = convert(source, output)
        output.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=".mitsuba-to-rt-", dir=output.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(result)
            if args.force:
                os.replace(temp, output)
            else:
                # Exclusive creation prevents a concurrent overwrite.
                os.link(temp, output)
                os.unlink(temp)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
    except (ValueError, OSError, ET.ParseError) as exc:
        parser.exit(1, f"mitsuba_to_rt: {exc}\n")


if __name__ == "__main__":
    main()
