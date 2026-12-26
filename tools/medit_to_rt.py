#!/usr/bin/env python3
"""Convert a 3D ASCII Medit .mesh surface to a renderable .rt scene."""
import argparse
import math
from pathlib import Path
import re
import sys
from ply_to_rt import PlyError, convert, scene_text, shape_lines, write_output, dxr_precision_info


def load(path):
    raw = path.read_bytes()
    if len(raw) > 64*1024*1024:
        raise PlyError('mesh exceeds 64 MiB')
    words = []
    for line in raw.decode('ascii').splitlines():
        words.extend(line.split('#', 1)[0].split())
    it = iter(words)
    def take():
        try: return next(it)
        except StopIteration: raise PlyError('truncated mesh')
    def integer():
        try: return int(take())
        except ValueError: raise PlyError('invalid integer')
    def number():
        try: value = float(take())
        except ValueError: raise PlyError('invalid number')
        if not math.isfinite(value): raise PlyError('non-finite coordinate')
        return value
    if take() != 'MeshVersionFormatted' or integer() not in (1, 2): raise PlyError('expected ASCII MeshVersionFormatted 1 or 2')
    if take() != 'Dimension' or integer() != 3: raise PlyError('only dimension 3 is supported')
    vertices, faces, seen = [], [], set()
    references = False
    while True:
        section = take()
        if section == 'End':
            if next(it, None) is not None: raise PlyError('unexpected data after End')
            break
        if section not in ('Vertices', 'Triangles', 'Quadrilaterals') or section in seen:
            raise PlyError('unsupported or repeated section: '+section)
        seen.add(section)
        count = integer()
        if count < 0 or count > 100000: raise PlyError('section count outside limit')
        if section == 'Vertices':
            for _ in range(count):
                vertices.append((number(), number(), number()))
                references |= integer() != 0
        else:
            width = 3 if section == 'Triangles' else 4
            for _ in range(count):
                faces.append(tuple(integer()-1 for _ in range(width)))
                references |= integer() != 0
        if len(faces) > 100000: raise PlyError('too many faces')
    if not vertices or not faces: raise PlyError('mesh needs vertices and surface faces')
    if any(i < 0 or i >= len(vertices) for face in faces for i in face): raise PlyError('invalid vertex index')
    return vertices, faces, references


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--material', default='medit_mesh')
    p.add_argument('--size', nargs=2, type=int, default=(640, 400))
    p.add_argument('--force', action='store_true')
    a = p.parse_args()
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]*', a.material): p.error('invalid material name')
    if any(v < 1 or v > 16384 for v in a.size): p.error('invalid image size')
    if a.input.resolve() == a.output.resolve(): p.error('input and output must differ')
    try:
        vertices, faces, references = load(a.input)
        triangles = convert(vertices, faces, a.material, 1., (0., 0., 0.))
        output = scene_text(triangles, a.material, (.68, .72, .78), *a.size)
        write_output(a.output, output, a.force)
        if references: print('medit_to_rt: nonzero reference labels are not preserved', file=sys.stderr)
        for message in dxr_precision_info(triangles): print('medit_to_rt: '+message, file=sys.stderr)
    except (OSError, UnicodeError, PlyError) as exc:
        print('medit_to_rt: '+str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__': raise SystemExit(main())
