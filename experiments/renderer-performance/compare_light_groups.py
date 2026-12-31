"""Compare explicit-light sums from a Studio .layers capture to Cycles light groups."""
import argparse
import csv
from pathlib import Path
import sys

import numpy as np
import OpenEXR


def compare(reference, layer, captures):
    channels = reference.channels()
    shape = channels[f'{layer}.Combined'].pixels.shape[:2]
    prefix = f'{layer}.Combined_Studio'
    groups = sorted(key for key in channels if key.startswith(prefix))
    if not groups or groups != [prefix+f'{i+1:03}' for i in range(len(groups))]:
        raise ValueError('expected contiguous Studio light groups')
    stacks = []
    for path in captures:
        layout = (len(groups)+3, *shape, 4)
        if path.stat().st_size != np.prod(layout)*4:
            raise ValueError(f'{path}: incompatible capture size')
        stacks.append(np.memmap(path, dtype='<f4', mode='r', shape=layout))
    y = np.array([.2126, .7152, .0722])
    for i, key in enumerate(groups):
        ref = channels[key].pixels[:, :, :3]
        if not np.isfinite(ref).all():
            raise ValueError(f'nonfinite Cycles lamp {i+1}')
        mean = float(ref.mean((0, 1), dtype=np.float64) @ y)
        for path, stack in zip(captures, stacks):
            actual = stack[i, :, :, :3]
            if not np.isfinite(actual).all():
                raise ValueError(f'nonfinite Studio lamp {i+1}')
            measured = float(actual.mean((0, 1), dtype=np.float64) @ y)
            rmse = np.sqrt(np.mean(np.square(actual-ref, dtype=np.float64)))
            yield path, i+1, mean, measured, measured-mean, float(rmse)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('--layer', required=True)
    parser.add_argument('captures', type=Path, nargs='+')
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator='\n')
    writer.writerow(('capture','lamp','cycles_Y','studio_Y','delta_Y','rmse'))
    with OpenEXR.File(str(args.reference)) as reference:
        writer.writerows(compare(reference,args.layer,args.captures))


if __name__ == '__main__':
    main()
