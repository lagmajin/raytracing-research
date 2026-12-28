"""Audit linear GPU transport planes and export matched Standard previews."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
from pfm import read_pfm


def audit(path, output):
    beauty = read_pfm(path)
    height, width = beauty.shape[:2]
    if (height, width) != (1080, 1920):
        raise ValueError('Classroom diagnostic regions require Full HD')
    regions = {'ceiling': np.s_[:180, 200:1300], 'desks': np.s_[670:980, 60:1040],
               'window': np.s_[:640, 1560:], 'wall': np.s_[300:720, 1350:1600]}
    output.mkdir(parents=True, exist_ok=True)
    # Exclude visible emitters and their antialiased boundaries from
    # the ceiling diagnostic so a few bright pixels cannot dominate.
    mask = np.zeros((height,width),dtype=bool)
    mask[regions['ceiling']] = True
    mask &= read_pfm(path.with_suffix('.emission.pfm')).max(axis=2)<1e-5
    regions['ceiling_without_emitters'] = mask
    total = np.zeros_like(beauty)
    metrics = {}
    for key in ('emission', 'point', 'window', 'direct', 'indirect', 'combined'):
        rgb = total if key == 'combined' else read_pfm(path.with_suffix('.'+key+'.pfm'))
        if rgb.shape != beauty.shape:
            raise ValueError(key+' dimensions differ')
        if key != 'combined':
            total += rgb
        metrics[key] = {name: float(np.mean(rgb[rect] @ [.2126, .7152, .0722]))
                        for name, rect in regions.items()}
        x = np.clip(rgb, 0, 1)
        srgb = np.where(x <= .0031308, 12.92*x, 1.055*x**(1/2.4)-.055)
        Image.fromarray(np.rint(255*srgb).astype('uint8')).save(output/(key+'.png'))
    diff = total-beauty
    metrics['rmse'] = float(np.sqrt(np.mean(diff**2)))
    metrics['max_abs'] = float(np.max(np.abs(diff)))
    print(json.dumps(metrics, indent=2))
    if not np.allclose(total, beauty, rtol=2e-5, atol=2e-5):
        raise ValueError('linear pass sum does not match beauty')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('beauty', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    audit(args.beauty, args.output)
