"""Capture Studio transport layers and compare scene-linear means to Cycles."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import OpenEXR


def measure(rgb):
    if not np.isfinite(rgb).all():
        raise ValueError('nonfinite radiance')
    return float(rgb.mean((0, 1), dtype=np.float64) @ [.2126, .7152, .0722])


def cycles(file, layer):
    channels = file.channels()

    def rgb(name):
        return channels[layer + '.' + name].pixels[:, :, :3].astype(np.float32)

    beauty = rgb('Combined')
    parts = [sum(rgb(k + 'Col') * rgb(k + suffix)
                 for k in ('Diff', 'Gloss', 'Trans')) for suffix in ('Dir', 'Ind')]
    return beauty, *parts, beauty - parts[0] - parts[1]


def studio(root, api, args):
    folder = root / api
    keys = ('Beauty', 'aov_direct', 'aov_bounced', 'remainder')
    if args.include_indirect_emission:
        keys = ('Beauty', 'aov_direct', 'transport_indirect', 'transport_other')
    if args.scene:
        repo = Path(__file__).resolve().parents[2]
        sys.path[:0] = [str(repo / 'apps/ray_studio'), str(repo / 'tools')]
        import resident
        folder.mkdir(parents=True, exist_ok=True)
        layers = resident.transport(args.scene.resolve(), folder.resolve(),
                                    dict(backend=api, depth=args.depth), args.spp)
        for key in keys:
            OpenEXR.File({}, dict(RGB=np.ascontiguousarray(layers[key]))).write(
                str(folder / (key + '.exr')))
    return [OpenEXR.File(str(folder / (k + '.exr'))).channels()['RGB'].pixels for k in keys]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('root', type=Path)
    parser.add_argument('--layer', required=True)
    parser.add_argument('--scene', type=Path, help='capture fresh layers from native .rt')
    parser.add_argument('--depth', type=int, default=4)
    parser.add_argument('--spp', type=int, default=12)
    parser.add_argument('--include-indirect-emission', action='store_true',
                        help='Report textured emission after two or more scatters in indirect instead of other')
    args = parser.parse_args()
    ref = cycles(OpenEXR.File(str(args.reference)), args.layer)
    results = {}
    for name in ('cycles', 'dxr', 'vulkan'):
        layers = ref if name == 'cycles' else studio(args.root, name, args)
        if any(x.shape != ref[0].shape for x in layers):
            raise ValueError('resolution mismatch')
        results[name] = dict(zip(('beauty', 'direct', 'indirect', 'other'), map(measure, layers)))
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
