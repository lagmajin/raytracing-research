#!/usr/bin/env python3
"""Convert the static Haines Neutral File Format scene subset to .rt."""
import argparse
import math
from pathlib import Path
import struct
import sys

from ply_to_rt import PlyError, convert, dxr_precision_info, shape_lines, write_output

LIMIT = 64 * 1024 * 1024


def need(condition, message):
    if not condition:
        raise ValueError(message)


def nums(words, count, context):
    need(len(words) == count, f'{context}: expected {count} numbers')
    result = tuple(float(x) for x in words)
    need(all(math.isfinite(x) for x in result), f'{context}: non-finite number')
    return result


def import_nff(path, light_size, light_radiance, cone_segments):
    need(path.stat().st_size <= LIMIT, 'input exceeds 64 MiB')
    rows = []
    with path.open(encoding='utf-8-sig') as source:
        for line_no, line in enumerate(source, 1):
            need(line_no <= 2_000_000 and len(line) <= 1_000_000, 'too many lines or line too long')
            words = line.split('#', 1)[0].split()
            if words:
                rows.append((line_no, words))
    camera = None
    env = (0., 0., 0.)
    lights, shapes, materials = [], [], []
    material = None
    warnings = set()
    i = 0
    while i < len(rows):
        line, words = rows[i]
        i += 1
        op, args = words[0], words[1:]
        try:
            if op == 'v':
                need(not args and camera is None, 'expected one viewpoint block')
                fields = {}
                for _ in range(6):
                    need(i < len(rows), 'truncated viewpoint')
                    _, field = rows[i]
                    i += 1
                    need(field[0] in ('from', 'at', 'up', 'angle', 'hither', 'resolution') and field[0] not in fields, 'invalid viewpoint field')
                    fields[field[0]] = nums(field[1:], {'from':3, 'at':3, 'up':3, 'angle':1, 'hither':1, 'resolution':2}[field[0]], field[0])
                need(len(fields) == 6, 'incomplete viewpoint')
                width, height = fields['resolution']
                need(width.is_integer() and height.is_integer() and 1 <= width <= 16384 and 1 <= height <= 16384, 'invalid resolution')
                need(height > 1, 'NFF pixel-center field of view is undefined for one image row')
                angle, near = fields['angle'][0], fields['hither'][0]
                need(0 < angle < 179 and near >= 0, 'invalid camera angle or hither')
                eye, target, up = fields['from'], fields['at'], fields['up']
                up_scale = max(abs(v) for v in up)
                need(up_scale > 0, 'invalid camera up vector')
                up = tuple(v/up_scale for v in up)
                f = tuple(target[j]-eye[j] for j in range(3))
                cross = (f[1]*up[2]-f[2]*up[1], f[2]*up[0]-f[0]*up[2], f[0]*up[1]-f[1]*up[0])
                f2, cross2 = sum(x*x for x in f), sum(x*x for x in cross)
                need(math.isfinite(f2) and math.isfinite(cross2) and f2 > 0 and cross2 > 0, 'invalid camera basis for renderer')
                # NFF's angle spans the centers of the top and bottom pixel rows,
                # whereas the renderer's field of view spans the image edges.
                vertical_tan = math.tan(math.radians(angle)/2)*height/(height-1)
                hfov = math.degrees(2*math.atan(vertical_tan*width/height))
                need(0 < hfov < 179, 'horizontal field of view outside renderer range')
                camera = (int(width), int(height), eye, target, up, hfov)
                if near: warnings.add('hither near clipping is not represented')
            elif op == 'b':
                env = nums(args, 3, 'background')
                need(all(c >= 0 for c in env), 'background must be non-negative')
                if any(env): warnings.add('background color becomes environment illumination')
            elif op == 'l':
                need(len(args) in (3, 6), 'light needs position and optional RGB')
                values = nums(args, len(args), 'light')
                color = values[3:] if len(values) == 6 else (1., 1., 1.)
                need(all(c >= 0 for c in color), 'light RGB must be non-negative')
                lights.append((values[:3], color))
                need(len(lights) <= 10_000, 'too many lights')
                warnings.add('point lights are approximated by downward-facing area lights')
            elif op == 'f':
                r, g, b, kd, ks, shine, trans, ior = nums(args, 8, 'fill')
                need(all(0 <= c <= 1 for c in (r, g, b, kd, ks, trans)) and shine >= 0 and ior >= 0, 'invalid fill values')
                need(trans == 0, 'transparent materials are unsupported')
                if ks: warnings.add('specular material terms are approximated as diffuse')
                material = f'nff_mat_{len(materials)}'
                materials.append((material, (r*kd, g*kd, b*kd)))
                need(len(materials) <= 100_000, 'too many materials')
            elif op == 's':
                need(material is not None, 'sphere requires a preceding fill')
                x, y, z, radius = nums(args, 4, 'sphere')
                need(radius > 0, 'sphere radius must be positive')
                try:
                    rounded = [struct.unpack('<f', struct.pack('<f', v))[0] for v in (x, y, z, radius)]
                    if not all(math.isfinite(v) for v in rounded) or rounded[3] <= 0:
                        warnings.add('DXR sphere coordinates or radius exceed float32 range')
                    elif max(abs(a-b) for a, b in zip((x, y, z), rounded)) / radius > 1e-3:
                        warnings.add('DXR sphere position loses significant float32 precision')
                except (OverflowError, struct.error):
                    warnings.add('DXR sphere coordinates or radius exceed float32 range')
                shapes.append(('sphere', material, (x, y, z, radius)))
            elif op == 'p':
                need(material is not None and len(args) == 1, 'polygon needs a preceding fill and vertex count')
                count = int(args[0])
                need(3 <= count <= 100_000 and i+count <= len(rows), 'invalid polygon vertex count')
                points = [nums(rows[i+j][1], 3, 'polygon vertex') for j in range(count)]
                i += count
                triangles = convert(points, [tuple(range(count))], material, 1, (0, 0, 0))
                for a, b, c in triangles:
                    u = tuple(b[k]-a[k] for k in range(3))
                    v = tuple(c[k]-a[k] for k in range(3))
                    area = math.hypot(u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
                    need(math.isfinite(area) and area > 1e-12, 'polygon triangle is too small for the renderer')
                for warning in dxr_precision_info(triangles): warnings.add('DXR: '+warning)
                shapes.extend(('triangle', material, t) for t in triangles)
            elif op == 'c':
                need(material is not None and not args and i+2 <= len(rows), 'cone needs a preceding fill and two coordinate lines')
                base = nums(rows[i][1], 4, 'cone base')
                apex = nums(rows[i+1][1], 4, 'cone apex')
                i += 2
                rb, ra = base[3], apex[3]
                need(rb >= 0 and ra >= 0 and (rb > 0 or ra > 0), 'negative or zero cone radii are unsupported')
                axis = tuple(apex[k]-base[k] for k in range(3))
                length = math.hypot(*axis)
                need(math.isfinite(length) and length > 0, 'cone axis must be finite and nonzero')
                w = tuple(x/length for x in axis)
                ref = (1., 0., 0.) if abs(w[0]) < .9 else (0., 1., 0.)
                u = (w[1]*ref[2]-w[2]*ref[1], w[2]*ref[0]-w[0]*ref[2], w[0]*ref[1]-w[1]*ref[0])
                n = math.hypot(*u)
                u = tuple(x/n for x in u)
                v = (w[1]*u[2]-w[2]*u[1], w[2]*u[0]-w[0]*u[2], w[0]*u[1]-w[1]*u[0])
                def ring(center, radius, j):
                    phi = 2*math.pi*j/cone_segments
                    return tuple(center[k]+radius*(math.cos(phi)*u[k]+math.sin(phi)*v[k]) for k in range(3))
                triangles = []
                for j in range(cone_segments):
                    b0, b1 = ring(base, rb, j), ring(base, rb, (j+1)%cone_segments)
                    a0, a1 = ring(apex, ra, j), ring(apex, ra, (j+1)%cone_segments)
                    if rb > 0: triangles.append((b0, b1, a1))
                    if ra > 0: triangles.append((b0, a1, a0))
                for a, b, c in triangles:
                    du, dv = tuple(b[k]-a[k] for k in range(3)), tuple(c[k]-a[k] for k in range(3))
                    area = math.hypot(du[1]*dv[2]-du[2]*dv[1], du[2]*dv[0]-du[0]*dv[2], du[0]*dv[1]-du[1]*dv[0])
                    need(math.isfinite(area) and area > 1e-12, 'cone triangle is degenerate or too small for the renderer')
                for warning in dxr_precision_info(triangles): warnings.add('DXR: '+warning)
                shapes.extend(('triangle', material, t) for t in triangles)
                warnings.add(f'cones and cylinders use {cone_segments} flat-sided segments')
            else:
                raise ValueError(f'unsupported NFF directive: {op}')
            need(len(shapes) <= 500_000, 'too many shapes')
        except (ValueError, OverflowError, PlyError) as exc:
            raise ValueError(f'{path}:{line}: {exc}') from exc
    need(camera is not None and shapes, 'scene requires a viewpoint and at least one shape')
    width, height, eye, target, up, hfov = camera
    fmt = lambda seq: ' '.join(format(v, '.17g') for v in seq)
    output = [f'size {width} {height}', 'camera '+fmt((*eye, *target, *up, hfov)), 'env '+fmt(env)]
    for name, color in materials:
        output.append(f'material {name} diffuse '+fmt(color))
    for j, (position, color) in enumerate(lights):
        radiance = tuple(c*light_radiance for c in color)
        need(all(math.isfinite(c) for c in radiance), 'light radiance overflow')
        name = f'nff_light_{j}'
        x, y, z = position
        corner = (x-light_size/2, y, z-light_size/2)
        need(all(math.isfinite(v) for v in corner), 'light position overflow')
        output.append(f'material {name} light '+fmt(radiance))
        output.append(f'quad {name} '+fmt((*corner, light_size, 0, 0, 0, 0, light_size)))
    for kind, name, value in shapes:
        if kind == 'sphere': output.append(f'sphere {name} '+fmt(value))
        else: output.extend(shape_lines([value], name))
    return '\n'.join(output)+'\n', sorted(warnings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--light-size', type=float, default=.05, help='side length of approximate area lights')
    parser.add_argument('--light-radiance', type=float, default=20., help='radiance multiplier for approximate area lights')
    parser.add_argument('--cone-segments', type=int, default=32, help='cone and cylinder circumferential segments (3–512)')
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    try:
        need(math.isfinite(args.light_size) and math.isfinite(args.light_size*args.light_size) and args.light_size*args.light_size > 1e-12 and math.isfinite(args.light_radiance) and args.light_radiance >= 0, 'invalid light options or degenerate light size')
        need(3 <= args.cone_segments <= 512, 'cone segments must be between 3 and 512')
        need(args.input.resolve() != args.output.resolve(), 'output must differ from input')
        content, warnings = import_nff(args.input, args.light_size, args.light_radiance, args.cone_segments)
        write_output(args.output.resolve(), content, args.force)
        for warning in warnings:
            print('nff_to_rt: warning: '+warning, file=sys.stderr)
    except (OSError, ValueError, UnicodeError, PlyError) as exc:
        parser.exit(1, f'nff_to_rt: {exc}\n')


if __name__ == '__main__': main()
