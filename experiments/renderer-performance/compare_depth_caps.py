"""Compare cumulative indirect EXRs at successive depth caps without clipping differences."""
import argparse
from pathlib import Path

import numpy as np
import OpenEXR

from compare_studio_transport import measure


def read_step(ref, layer, folder):
    with OpenEXR.File(str(ref)) as f:
        channels = f.channels()
        lobes = [channels[f'{layer}.{k}Col'].pixels[:, :, :3] *
                 channels[f'{layer}.{k}Ind'].pixels[:, :, :3]
                 for k in ('Diff', 'Gloss', 'Trans')]
    values = [measure(x) for x in lobes]
    total = sum(lobes)
    # Partition by the dominant reference lobe, not a Studio material ID.
    dominant = np.argmax([x @ np.array([.2126, .7152, .0722], np.float32)
                           for x in lobes], axis=0)
    for api in ('dxr', 'vulkan'):
        with OpenEXR.File(str(folder / api / 'transport_indirect.exr')) as f:
            actual = f.channels()['RGB'].pixels
            if actual.shape != total.shape:
                raise ValueError('mismatched dimensions')
            values.append(measure(actual))
            error = actual - total
            values.extend(measure(error * (dominant == k)[:, :, None]) for k in range(3))
    return np.array(values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--layer', required=True)
    parser.add_argument('--step', nargs=2, action='append', required=True, type=Path,
                        metavar=('CYCLES_EXR', 'STUDIO_ROOT'))
    args = parser.parse_args()
    previous = np.zeros(11)
    print('step Cycles.D G T DXR err.D G T Vulkan err.D G T')
    for index, (ref, root) in enumerate(args.step, 1):
        current = read_step(ref, args.layer, root)
        print(index, 'total', *current.round(9))
        # Dominance masks can move with depth. Only difference the totals.
        delta = current - previous
        print(index, 'increment Cycles DXR Vulkan', *np.round(
            [sum(delta[:3]), delta[3], delta[7]], 9))
        previous = current


if __name__ == '__main__':
    main()
