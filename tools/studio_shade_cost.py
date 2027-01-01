"""Estimate components of a fused Studio shade dispatch from controlled builds.

Inputs are separate --stages logs from OFF, NOEYE and PICK builds in that order.
This estimates marginal GPU times. It cannot attribute individual instructions.
"""
import argparse
import math
from pathlib import Path
from statistics import median


def read_stage(path, backend, mode):
    prefix = f'{backend} {mode} intersection material shadow (ms) '
    samples = []
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if line.startswith(prefix):
            row = tuple(map(float, line[len(prefix):].split()))
            if len(row) != 3 or not all(math.isfinite(v) and v >= 0 for v in row):
                raise ValueError(f'invalid stage row in {path}')
            samples.append(row[1])
    if len(samples) < 3:
        raise ValueError(f'need three or more matching stage rows in {path}')
    return samples


def estimates(full, no_nee, pick):
    if not len(full) == len(no_nee) == len(pick):
        raise ValueError('use equal numbers of runs')
    f, m, p = map(median, (full, no_nee, pick))
    # Keep negative differences visible. Different register pressure or load
    # can make a nominally shorter shader more expensive.
    return m, p-m, f-p, f


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backend', choices=['dxr', 'vulkan'])
    parser.add_argument('full', type=Path)
    parser.add_argument('no_nee', type=Path)
    parser.add_argument('pick', type=Path)
    parser.add_argument('--mode', default='base')
    args = parser.parse_args()
    rows = [read_stage(file, args.backend, args.mode)
            for file in (args.full, args.no_nee, args.pick)]
    print('material_and_continuation_ms pick_delta_ms remaining_nee_delta_ms full_shade_ms')
    print(*[round(v, 3) for v in estimates(*rows)])
