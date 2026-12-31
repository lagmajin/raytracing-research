"""Convert --studio-timings stderr into a CMake suffix cost setting."""
import argparse
import math
from pathlib import Path
import re
from statistics import median


def profile(logs):
    observations = []
    depth = None
    for log in logs:
        records = re.findall(r'^studio_bounces_ms=([^\r\n]+)', log, re.MULTILINE)
        if not records:
            raise ValueError('missing studio_bounces_ms')
        for record in records:
            ms = [float(v) for v in record.rstrip(',').split(',')]
            if len(ms) < 3 or any(not math.isfinite(x) or x <= 0 for x in ms):
                raise ValueError('expected positive GPU timings for at least three vertices')
            if depth is not None and depth != len(ms):
                raise ValueError('mixed path depths')
            depth = len(ms)
            observations.append([sum(ms[k:])/sum(ms) for k in (1, 2)])
    return [max(1, round(median(column)*1000)) for column in zip(*observations)]


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('api', choices=['dxr', 'vulkan'])
    p.add_argument('logs', type=Path, nargs='+')
    args = p.parse_args()
    a, b = profile(path.read_text(encoding='utf-8-sig') for path in args.logs)
    print(f'-DRT_{args.api.upper()}_SUFFIX_COST={a},{b}')
