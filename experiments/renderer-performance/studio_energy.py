"""Compare linear energy partitions from Cycles --passes and Studio light layers."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np
import OpenEXR

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'apps/ray_studio'), str(ROOT/'tools')]
import resident


def summarize(beauty, camera, direct, indirect):
    terms = dict(beauty=beauty, camera=camera, direct=direct, indirect=indirect)
    if any(t.shape != beauty.shape or not np.isfinite(t).all() for t in terms.values()):
        raise ValueError('Invalid energy planes')
    y = np.array([.2126, .7152, .0722])
    result = {name: float((rgb @ y).mean()) for name, rgb in terms.items()}
    result['closure_mae'] = float(np.abs(beauty-camera-direct-indirect).mean())
    return result


def cycles(path):
    exr = OpenEXR.File(str(path))
    channels = exr.channels()
    prefix, = [k[:-8] for k in channels if k.endswith('Combined')]

    def read(name):
        return channels[prefix+name].pixels[:, :, :3].astype(np.float64)

    beauty = read('Combined')
    def term(suffix):
        return sum(read(k+'Col')*read(k+suffix) for k in ('Diff','Gloss','Trans'))

    return beauty.shape, summarize(beauty, read('Emit')+read('Env'), term('Dir'), term('Ind'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('scene', type=Path)
    parser.add_argument('--spp', type=int, default=48)
    parser.add_argument('--depth', type=int, default=5)
    args = parser.parse_args()
    scene = args.scene.resolve()
    if int(scene.with_suffix('.wfl').read_text().split()[0]) < 3:
        parser.error('Camera emission needs three spare lamp alpha channels')
    shape, reference = cycles(args.reference)
    results = {'cycles': reference}
    for api in ('dxr','vulkan'):
        with tempfile.TemporaryDirectory() as temp:
            layers = resident.transport(scene, Path(temp), dict(backend=api, depth=args.depth), args.spp)
            if layers['Beauty'].shape != shape:
                raise ValueError('Reference dimensions differ')
            results[api] = summarize(*(layers[k] for k in (
                'Beauty','camera_emission','transport_direct','transport_indirect')))
            del layers
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
