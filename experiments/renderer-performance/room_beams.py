"""Cold-view beams. No frame reads hits or colors from another view."""
import json
from pathlib import Path
import sys
import numpy as np
from room_shutter import native, dest
from room_history import error

path=[-.032,-.02,-.008,.008,.02,.032]


def measure(room,api,connections=False):
    vk=api=='vulkan'
    common=dict(offsets=path,still=True,stereo=False)
    if vk:
        common.update(ray_only=True,variant='roomprofile',openings=True,panels=True)
    ref=dest/'beam-reference.npy'
    cand=dest/'beam-candidate.npy'
    base,_=native(room,api,'roomhq',6,**common,capture=ref)
    run=dict(paired=True,batches=25) if vk else dict(stereo_pair=True)
    r,_=native(room,api,'roomhq',6 if vk else 96,**common,**run,beam=not connections,connections=connections,capture=cand)
    a,b=(np.array(r['reference_ms'][2:]),np.array(r['batch_ms'][2:-1])) if vk else (
        np.array(r['baseline'])[:,0],np.array(r['dxr_samples'])[:,0])
    if not (len(a)==len(b) and np.all(a>0) and np.all(b>0)):
        raise RuntimeError('bad timings')
    x,y=np.load(ref),np.load(cand)
    metrics=error(x,y)
    fhd=(x.reshape(1080,2,1920,2,3).mean(axis=(1,3))-y.reshape(1080,2,1920,2,3).mean(axis=(1,3)))
    metrics['fhd_rmse']=float(np.mean(fhd.astype(float)**2)**.5)
    out=dict(room=room,api=api,build_ms=r['connection_ms' if connections else 'build_ms'],
             reference=base['sha256'],candidate=r['sha256'],error=metrics,
             full=float(np.median(a)),beam=float(np.median(b)),saved=float(1-np.median(b/a)),
             p95=float(np.percentile(b,95)),within=int((b<=5).sum()))
    if connections:
        out.update({k:r[k] for k in ('connection_walls','tubes','rejected_pairs','total_pairs','fully_blocked')})
    else:
        out.update(eligible=r['eligible'],total=r['total'])
    print(out,flush=True)
    out.update(reference_ms=a.tolist(),candidate_ms=b.tolist())
    if vk:
        out['reference_first']=r['order'][2:]
    return out


def audit(room):
    dst=dest/'beam-audit.npy'
    rows=[]
    for i in range(6):
        # Rotate the order, keeping identical bounds and changing the last eye.
        offsets=path[i:]+path[:i]
        r,_=native(room,'dxr','roomhq',6,still=True,stereo=False,beam=True,
                   offsets=offsets,capture=dst,beam_audit=True)
        im=np.load(dst)
        accepted=int(np.sum(im[:,:,0],dtype=float))
        wrong=int(np.sum(im[:,:,1],dtype=float))
        if wrong or not (0<accepted<=r['eligible']*256):
            raise RuntimeError((room,accepted,wrong))
        rows.append(dict(offset=offsets[-1],accepted=accepted,wrong=wrong,max_dt=float(im[:,:,2].max())))
        print(room,rows[-1],flush=True)
    return rows


def check_vulkan(room):
    results=[]
    for i in range(len(path)):
        offsets=path[i:]+path[:i]
        options=dict(offsets=offsets,still=True,stereo=False,ray_only=True,
                     variant='roomprofile',openings=True,panels=True)
        hashes=[native(room,'vulkan','roomhq',len(path),beam=b,**options)[0]['sha256']
                for b in (False,True)]
        if hashes[0]!=hashes[1]:
            raise RuntimeError((room,offsets[-1],hashes))
        results.append(dict(offset=offsets[-1],reference=hashes[0],candidate=hashes[1]))
        print(room,offsets[-1],hashes[0],flush=True)
    if len(set(r['reference'] for r in results))!=len(path):
        raise RuntimeError('camera did not move')
    return results


if __name__=='__main__':
    for api in sys.argv[1:] or ('vulkan','dxr','audit'):
        data={room:check_vulkan(room) if api=='check' else audit(room) if api=='audit' else measure(room,api) for room in ('bathroom','kitchen')}
        Path(f'docs/measurements/room-beam-{api}.json').write_text(json.dumps(data,indent=2)+'\n',newline='\n')
