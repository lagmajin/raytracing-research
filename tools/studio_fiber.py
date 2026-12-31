"""Measured native strand layouts. Never train on mixed GPU-load launches."""
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import median
import tempfile

import studio_profiles

LEAVES = (512,1024,2048,4096,8192,16384,32768)


FRAMES = ('rotate','oriented2','oriented','oriented8','oriented16','oriented32','adaptive')

def profile(a):
    path = studio_profiles.history_file(a)
    if not path:
        return None
    # A change to a shadow kernel must invalidate the decision too.
    if a.backend == 'dxr':
        build = Path(__file__).resolve().parents[1]/'build-hybrid-preview-dxr'
        stamp = max(p.stat().st_mtime_ns for p in build.glob('pathtrace.dxil.wave.qualityglass.*'))
    else:
        stamp = 0
    return path.with_suffix(f'.hair-{stamp}.json')


def load_class(row):
    samples = [other for own,other in row['loads'] if own >= 15]
    frames = row['gpu'][1:]
    if len(samples)<5 or len(frames)<3 or min(frames)<=0 or max(frames)>1.30*min(frames):
        return None
    if sum(v<=12 for v in samples)>=.75*len(samples):
        return 'quiet'
    if sum(v>=20 for v in samples)>=.7*len(samples):
        return 'busy'
    return None


def choose(rows, api):
    # Only compare launches with identical linear output. One failure vetoes
    # a layout, even if it happened during a load transition.
    baseline = 4096 if api=='dxr' else 0
    groups = defaultdict(lambda: defaultdict(list))
    bad = set()
    for row in rows:
        mode = row['mode']
        if mode not in FRAMES and mode!='selected' and not mode.startswith('leaf'):
            continue
        leaf = mode if mode in FRAMES else 0 if mode=='selected' else int(mode[4:])
        if row['max_abs']!=0 or not math.isfinite(row['ms']) or row['ms']<=0:
            bad.add(leaf)
            continue
        group = load_class(row)
        if group:
            groups[group][leaf].append(row['ms'])
    # Require repeated wins with a margin in at least one stable load
    # class and no material regression in another measured class.
    candidates = []
    for leaf in (0,)+LEAVES+FRAMES:
        if leaf in bad or baseline in bad or leaf==baseline:
            continue
        wins = []
        for data in groups.values():
            ref, trial = data[baseline],data[leaf]
            if not ref or not trial:
                continue
            ratio = median(trial)/median(ref)
            if ratio>1.02:
                wins = []
                break
            if min(len(ref),len(trial))>=2 and max(trial)<min(ref) and ratio<=.97:
                wins.append(ratio)
        if wins:
            candidates.append((max(wins),leaf))
    return min(candidates,key=lambda pair: pair[0])[1] if candidates else None


def save(a, rows):
    leaf = choose(rows,a.backend)
    path = profile(a)
    if leaf is None or path is None:
        return None
    path.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        json.dump(dict(version=1,leaf=leaf,rows=rows),f,allow_nan=False)
    Path(f.name).replace(path)
    return leaf


def lookup(a):
    fallback = 4096 if a.backend=='dxr' else 0
    if (getattr(a,'fiber_shadow','default')!='auto' or getattr(a,'gpu_memory','original')!='auto'
            or getattr(a,'scene_memory','original')!='auto'):
        return fallback
    try:
        path = profile(a)
        record = json.loads(path.read_text()) if path else {}
        leaf = record.get('leaf')
        if record.get('version')==1 and ((type(leaf) is int and leaf in (0,)+LEAVES) or leaf in FRAMES):
            return leaf
    except (OSError,ValueError,AttributeError):
        pass
    return fallback
