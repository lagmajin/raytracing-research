"""Measured native strand layouts. Never train on mixed GPU-load launches."""
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import median
import tempfile

import studio_profiles

LEAVES = (512,1024,2048,4096,8192,16384,32768)


FRAMES = ('rotate','oriented2','oriented','oriented8','oriented16','oriented32','oriented64','guided','adaptive')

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


def traffic_plan(leaves):
    # Reward avoidable candidate work weighted by distinct visits.
    cost=[]
    for leaf in leaves:
        total=0.
        for tests,visits,hits in leaf:
            if not (0<=hits<=tests and 0<=visits<=tests and bool(tests)==bool(visits)):
                raise ValueError('Invalid strand traffic')
            total+=(tests-hits)*(1+visits/max(1,tests))
        cost.append(total)
    if not cost or not sum(cost):
        raise ValueError('No measurable strand misses')
    mean=sum(cost)/len(cost)
    return ''.join('1' if c<.05*mean else '2' if c<.2*mean else '3' if c<.6*mean else '4' for c in cost)


def valid_plan(plan):
    return isinstance(plan,str) and 0<len(plan)<=1024 and not set(plan)-set('1234')


def read_plan(a):
    path=profile(a)
    if path:
        try:
            return traffic_plan(json.loads(path.with_suffix('.visits').read_text())['leaves'])
        except (OSError,ValueError,KeyError,TypeError):
            pass
    return None


def decode_traffic(rgb,log):
    import re
    def field(name):
        match=re.search(name+r'=(\d[0-9,]*)',log)
        if not match:
            raise ValueError('Missing '+name)
        return match[1].strip(',')
    base=int(field('fiber_instance_base'))
    counts=[int(k) for k in field('fiber_leaf_counts').split(',')]
    flat=rgb.reshape(-1,3)
    if (len(flat)<8192 or base+sum(counts)>1024 or sum(counts)!=int(field('fiber_blas'))
            or flat[:base].any() or flat[base+sum(counts):].any()
            or not (0<=flat.min() and flat.max()<2**24)):
        raise ValueError('Unsupported fiber pilot size or invalid counters')
    leaves=[]
    for n in counts:
        leaves.append(flat[base:base+n].astype(int).tolist())
        base+=n
    return dict(leaves=leaves,plan=traffic_plan(leaves))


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
    plan=getattr(a,'fiber_plan',None)
    if leaf=='guided' and not valid_plan(plan):
        return None
    path.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        json.dump(dict(version=1,leaf=leaf,rows=rows,plan=plan),f,allow_nan=False)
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
            if leaf=='guided':
                if not valid_plan(record.get('plan')):
                    return fallback
                a.fiber_plan=record['plan']
            return leaf
    except (OSError,ValueError,AttributeError):
        pass
    return fallback
