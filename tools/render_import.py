"""Prepare temporary scenes alongside converted assets without modifying originals."""
import math
from pathlib import Path
import subprocess
import sys

import numpy as np


def prepare(a, folder):
    ext = a.scene.suffix.lower()
    if ext == '.rt':
        return a.scene

    def convert(tool, target, *flags):
        script = Path(__file__).with_name(tool + '_to_rt.py')
        subprocess.run([sys.executable, script, a.scene, target, *flags], check=True)

    scene = folder / 'scene.rt'
    if ext in ('.xml', '.nff', '.stl', '.ply', '.off'):
        convert('mitsuba' if ext == '.xml' else ext[1:], scene)
        return scene
    assets = folder / 'assets'
    if ext == '.obj':
        convert('obj_mtl', assets)
    elif ext in ('.gltf', '.glb'):
        convert('gltf', assets, '--ignore-cameras', '--pbr-approx', '--emissive-approx')
    else:
        raise ValueError(f'Unsupported input {ext}')
    w, h = a.size
    if not (0 < min(w, h) and max(w, h) <= 16384 and 1 <= a.fov <= 160
            and -89 <= a.elevation <= 89 and math.isfinite(a.azimuth)
            and 0 <= a.key <= 1e6):
        raise ValueError('Invalid size, view angle or key light intensity')
    fragment = (assets / 'scene.rt').read_text(encoding='ascii')
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for line in fragment.splitlines():
        row = line.split()
        if row[:1] != ['obj']:
            continue
        matrix = np.array(row[3:], float).reshape(3, 4) if len(row)>3 else np.eye(3, 4)
        with (assets / row[2]).open() as mesh:
            vertices = np.array([v.split()[1:4] for v in mesh if v.startswith('v ')], float)
        points = vertices @ matrix[:, :3].T + matrix[:, 3]
        lo = np.minimum(lo, points.min(axis=0))
        hi = np.maximum(hi, points.max(axis=0))
    center = (lo + hi) / 2
    radius = np.linalg.norm(hi - lo) / 2
    if not 0 < radius < math.inf:
        raise ValueError('Invalid model bounds')
    az, el = map(math.radians, (a.azimuth, a.elevation))
    half = math.atan(math.tan(math.radians(a.fov / 2)) * min(w/h, h/w))
    direction = np.array([math.sin(az)*math.cos(el), math.sin(el), math.cos(az)*math.cos(el)])
    eye = center + direction * (1.05 * radius / math.sin(half))
    # Camera-relative softbox outside the bounding sphere, facing the model.
    right = np.array([math.cos(az), 0, -math.sin(az)])
    up = np.cross(direction, right)
    origin = center + radius * (2*direction + 1.5*up - 1.5*right)
    def vec(v):
        return ' '.join(map(str, v))
    result = assets / 'preview.rt'
    result.write_text(f'size {w} {h}\ncamera {vec(eye)} {vec(center)} 0 1 0 {a.fov}\n'
                      f'material preview_key light {a.key} {a.key} {a.key}\n'
                      f'quad preview_key {vec(origin)} {vec(radius*right)} {vec(-radius*up)}\n'
                      + fragment, encoding='ascii')
    return result
