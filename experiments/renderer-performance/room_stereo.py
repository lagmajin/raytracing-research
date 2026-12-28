"""Compare lateral camera paths with full traces at each captured endpoint."""
import json
import sys
from pathlib import Path

import numpy as np

from room_shutter import native


def reuse_count(offsets):
    """Cold two-slot LRU. Count only exact repeats at the native float precision."""
    recent=[]
    hits=0
    for x in offsets:
        key=float(np.float32(x))
        if not np.isfinite(key) or abs(key)>16:
            raise ValueError("invalid room offset")
        if key in recent:
            recent.remove(key)
            hits+=1
        recent.append(key)
        recent=recent[-2:]
    return hits


def render_path(room, api, offsets, **options):
    """Render one lateral path. Avoid allocating a cache on an all-miss path."""
    offsets=tuple(offsets)
    if api not in ('dxr','vulkan') or len(offsets)<2:
        raise ValueError("expected dxr or vulkan and at least two offsets")
    hits=reuse_count(offsets)
    if api=='vulkan':
        options.update(ray_only=True,variant='roomprofile',openings=True,panels=True,
                       fixed_primary=bool(hits),stereo_mask=bool(hits))
    row,im=native(room,api,'roomhq',len(offsets),still=True,stereo=bool(hits),
                  offsets=offsets,**options)
    row.update(cold_hits=hits)
    return row,im


def run(api, room, moving=False):
    results=[]
    vk=api!='dxr'
    backend='vulkan' if vk else 'dxr'
    for eye in ((0,) if moving else (0,1)):
        pair={}
        # Reverse order for the second eye.
        for cached in ((False, True) if not eye else (True, False)):
            options=dict(ray_only=True, variant='roomprofile', openings=True,
                         panels=True, fixed_primary=cached, paired=cached,
                         batches=15 if cached else 1,stereo_mask=cached and api=='mask') if vk else dict(stereo_pair=cached)
            n=(6 if vk else 42)+eye
            if not moving:
                n-=1
            else:
                options['offsets']=[-.032,-.02,-.008,.008,.02,.032]
            row,_=native(room,backend,'roomhq',n,still=True,stereo=cached,**options)
            pair[cached]=row
            print(api,room,eye,cached,row['sha256'][:10],row['ms'],flush=True)
        full, reuse=pair[False],pair[True]
        if full['sha256']!=reuse['sha256']:
            raise RuntimeError('HDR mismatch')
        if vk:
            a,b=reuse['reference_ms'][2:],reuse['batch_ms'][2:-1]
        else:
            a,b=([x[0] for x in reuse[key]] for key in ('baseline','dxr_samples'))
            assert len(a)==len(b)==n
        results.append(dict(final_eye=1 if moving else eye,reference_first=reuse['order'][2:] if vk else None,full_ms=a,reuse_ms=b,full_median=float(np.median(a)),
                            reuse_median=float(np.median(b)),full_sha256=full['sha256'],
                            reuse_sha256=reuse['sha256']))
    if not moving and results[0]['full_sha256']==results[1]['full_sha256']:
        raise RuntimeError('view did not change')
    return results


if __name__=='__main__':
    for name in sys.argv[1:] or ['vulkan','mask','dxr','dxr-sweep','mask-sweep']:
        api,_,mode=name.partition('-')
        data={room:run(api,room,mode=='sweep') for room in ('bathroom','kitchen')}
        Path(f'docs/measurements/room-stereo-{name}.json').write_text(
            json.dumps(data,indent=2)+'\n',newline='\n')
