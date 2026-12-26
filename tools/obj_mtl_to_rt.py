#!/usr/bin/env python3
"""Import static Wavefront OBJ and diffuse MTL into an .rt scene fragment."""
import argparse
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from ply_to_rt import _triangulate, dxr_precision_info

MAX_BYTES = 256 * 1024 * 1024
MAX_LINES = 4_000_000
MAX_VERTICES = 1_000_000
MAX_CORNERS = 3_000_000


def need(condition, message):
    if not condition:
        raise ValueError(message)


def lines(path):
    need(path.stat().st_size <= MAX_BYTES, f'file is too large: {path}')
    with path.open(encoding='utf-8-sig') as stream:
        for number, line in enumerate(stream, 1):
            need(number <= MAX_LINES and len(line) <= 1_000_000, f'{path}:{number}: file or line too large')
            line = line.split('#', 1)[0].strip()
            if line:
                yield number, line.split()


def numbers(args, count, label):
    need(len(args) == count, f'{label} requires {count} numbers')
    values = tuple(float(x) for x in args)
    need(all(math.isfinite(x) for x in values), f'{label} must be finite')
    return values


def read_mtl(path, materials, warnings):
    current = None
    for line, tokens in lines(path):
        op, args = tokens[0], tokens[1:]
        try:
            if op == 'newmtl':
                need(len(args) == 1 and args[0] not in materials, 'newmtl requires one unique name without spaces')
                current = {'color': (.8, .8, .8), 'texture': None}
                materials[args[0]] = current
            else:
                need(current is not None, 'material property occurs before newmtl')
                if op == 'Kd':
                    color = numbers(args, 3, 'Kd')
                    need(all(0 <= c <= 1 for c in color), 'Kd must be in [0,1]')
                    current['color'] = color
                elif op == 'map_Kd':
                    need(args and not args[0].startswith('-'), 'map_Kd options are unsupported')
                    need(current['texture'] is None, 'duplicate map_Kd')
                    current['texture'] = path.parent / ' '.join(args)
                elif op in ('d', 'Tr'):
                    value = numbers(args, 1, op)[0]
                    need(value == (1 if op == 'd' else 0), 'transparent materials are unsupported')
                elif op == 'Ke':
                    need(all(v == 0 for v in numbers(args, 3, op)), 'emissive materials are unsupported')
                elif op in ('Ka', 'Ks', 'Tf'):
                    numbers(args, 3, op)
                    warnings.add(op)
                elif op in ('Ns', 'Ni', 'illum'):
                    numbers(args, 1, op)
                    warnings.add(op)
                else:
                    raise ValueError(f'unsupported MTL directive: {op}')
        except ValueError as exc:
            raise ValueError(f'{path}:{line}: {exc}') from exc


def resolve(raw, count, kind):
    need(re.fullmatch(r'[+-]?\d+', raw) is not None, f'invalid {kind} index')
    n = int(raw)
    value = n-1 if n > 0 else count+n
    need(n != 0 and 0 <= value < count, f'{kind} index out of range')
    return value


def read_obj(path, uv_origin):
    vertices, uv, normals, records, libs, faces = [], [], [], [], [], []
    current, corners = None, 0
    for line, tokens in lines(path):
        op, args = tokens[0], tokens[1:]
        try:
            if op == 'v':
                vertices.append(numbers(args, 3, 'v'))
                need(len(vertices) <= MAX_VERTICES, 'too many vertices')
                records.append(('v', vertices[-1]))
            elif op == 'vt':
                u, v = numbers(args, 2, 'vt')
                uv.append((u, 1-v if uv_origin == 'bottom' else v))
                need(len(uv) <= MAX_VERTICES, 'too many texture coordinates')
                records.append(('vt', uv[-1]))
            elif op == 'vn':
                n = numbers(args, 3, 'vn')
                scale = max(abs(v) for v in n)
                need(scale > 0, 'zero normal')
                scaled = tuple(v/scale for v in n)
                length = math.hypot(*scaled)
                n = tuple(v/length for v in scaled)
                normals.append(n)
                need(len(normals) <= MAX_VERTICES, 'too many normals')
                records.append(('vn', n))
            elif op == 'mtllib':
                need(args, 'mtllib requires at least one filename')
                libs.extend(path.parent / name for name in args)
            elif op == 'usemtl':
                need(len(args) == 1, 'usemtl requires one material name without spaces')
                current = args[0]
                records.append(('usemtl', current))
            elif op == 'f':
                need(len(args) >= 3, 'face must have at least three vertices')
                corners += len(args)
                need(corners <= MAX_CORNERS, 'too many face corners')
                face = []
                for ref in args:
                    parts = ref.split('/')
                    need(1 <= len(parts) <= 3 and parts[0], 'invalid face reference')
                    v = resolve(parts[0], len(vertices), 'vertex')
                    t = resolve(parts[1], len(uv), 'texture') if len(parts) > 1 and parts[1] else None
                    n = resolve(parts[2], len(normals), 'normal') if len(parts) > 2 and parts[2] else None
                    need(not (len(parts) == 2 and t is None) and not (len(parts) == 3 and n is None), 'invalid face reference')
                    face.append((v, t, n))
                need(all((x[1] is None) == (face[0][1] is None) and (x[2] is None) == (face[0][2] is None) for x in face), 'mixed corner attributes are unsupported')
                _triangulate([vertices[x[0]] for x in face])
                for i in range(1, len(face)-1):
                    p, q, r = (vertices[face[j][0]] for j in (0, i, i+1))
                    u, v = [q[k]-p[k] for k in range(3)], [r[k]-p[k] for k in range(3)]
                    area = math.hypot(u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
                    need(math.isfinite(area) and area > 1e-12, 'face triangle is too small for OBJ loader')
                records.append(('f', face))
                faces.append((current, face[0][1] is not None))
            elif op in ('o', 'g', 's'):
                continue
            else:
                raise ValueError(f'unsupported OBJ directive: {op}')
        except ValueError as exc:
            raise ValueError(f'{path}:{line}: {exc}') from exc
    need(faces, 'OBJ has no faces')
    return records, libs, faces, vertices


def texture_to_pfm(source, target):
    need(source.stat().st_size <= MAX_BYTES, 'texture is too large')
    if source.suffix.lower() == '.pfm':
        from pfm import read_pfm
        img = read_pfm(source)
        need((img >= 0).all() and (img <= 1).all(), 'PFM albedo must be in [0,1]')
        shutil.copyfile(source, target)
    else:
        from image_to_pfm import load_image, convert, write_pfm
        rgba, alpha = load_image(source)
        rgb, magic = convert(rgba, alpha, 'srgb', 'rgb', 'ignore', (0, 0, 0))
        write_pfm(target, rgb, magic, False)


def convert(source, output, prefix, uv_origin):
    records, libraries, faces, vertices = read_obj(source, uv_origin)
    triangles = ((vertices[face[0][0]], vertices[face[i][0]], vertices[face[i+1][0]])
                 for op, face in records if op == 'f' for i in range(1, len(face)-1))
    for warning in dxr_precision_info(triangles):
        print('DXR warning: '+warning, file=sys.stderr)
    materials, warnings = {}, set()
    for library in libraries:
        read_mtl(library, materials, warnings)
    for name, has_uv in faces:
        if name is not None:
            need(name in materials, f'unknown OBJ material: {name}')
            need(has_uv or materials[name]['texture'] is None, f'textured material {name} requires UV coordinates')
    name_map = {name: f'{prefix}_mat_{i}' for i, name in enumerate(materials)}
    scene = [f'material {prefix}_default diffuse 0.8 0.8 0.8']
    for i, (name, mat) in enumerate(materials.items()):
        scene.append('material {} diffuse {}'.format(name_map[name], ' '.join(format(x, '.17g') for x in mat['color'])))
        if mat['texture'] is not None:
            name_out = f'texture_{i}.pfm'
            texture_to_pfm(mat['texture'], output/name_out)
            scene.append(f'albedo-map {name_map[name]} {name_out}')
    mesh = []
    for op, value in records:
        if op in ('v', 'vt', 'vn'):
            mesh.append(op+' '+' '.join(format(x, '.17g') for x in value))
        elif op == 'usemtl':
            need(value in name_map, f'unknown OBJ material: {value}')
            mesh.append('usemtl '+name_map[value])
        else:
            refs = []
            for v, t, n in value:
                v, t, n = v+1, '' if t is None else t+1, '' if n is None else n+1
                refs.append(f'{v}/{t}/{n}' if n != '' else f'{v}/{t}' if t != '' else str(v))
            mesh.append('f '+' '.join(refs))
    scene.append(f'obj {prefix}_default mesh.obj')
    (output/'mesh.obj').write_text('\n'.join(mesh)+'\n', encoding='ascii')
    (output/'scene.rt').write_text('\n'.join(scene)+'\n', encoding='ascii')
    if warnings:
        print('MTL properties approximated as diffuse: '+', '.join(sorted(warnings)), file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output_directory', type=Path, help='new directory for scene.rt, mesh.obj and textures')
    parser.add_argument('--material-prefix', default='obj', help='unique imported material prefix')
    parser.add_argument('--uv-origin', choices=('bottom', 'top'), default='bottom', help='source OBJ UV origin (default bottom)')
    args = parser.parse_args()
    try:
        need(not args.output_directory.exists(), 'output directory already exists')
        need(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', args.material_prefix) is not None, 'invalid material prefix')
        with tempfile.TemporaryDirectory(dir=args.output_directory.parent, prefix='.obj-import-') as temp:
            target = Path(temp)/'result'
            target.mkdir()
            convert(args.input, target, args.material_prefix, args.uv_origin)
            os.rename(target, args.output_directory)
    except (ValueError, OSError, UnicodeError, ImportError) as exc:
        parser.exit(1, f'obj_mtl_to_rt: {exc}\n')


if __name__ == '__main__':
    main()
