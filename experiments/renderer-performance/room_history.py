"""Choose a verified fixed 4 spp interior pipeline from local GPU timings."""
import argparse
import hashlib
import math
import json
from pathlib import Path
import shutil
from statistics import median
import subprocess

import numpy as np
from room_shutter import native, dest, root, material_scene, display


def fingerprint(room, api, still=False, panels=False, openings=False, fixed=False):
    # Cache only on an unambiguous NVIDIA machine. Other systems can still train.
    gpu = subprocess.check_output(['nvidia-smi','--query-gpu=uuid,driver_version',
                                   '--format=csv,noheader'],text=True).strip()
    if not gpu or len(gpu.splitlines()) != 1:
        raise ValueError('expected a single NVIDIA adapter')
    build = Path('build-hybrid-preview-'+api)
    files = (['Release/rt_dxr.exe','pathtrace.dxil.roomhq','pathtrace.dxil.roomprofile']
             if api == 'dxr' else ['Release/rt_nri_vk_gbuffer_probe.exe','cuts/roomtrim.spv',
                                   'cuts/roomprofile.spv'])
    if still:
        files.append('pathtrace.dxil.roomstill' if api=='dxr' else 'cuts/roomstill.spv')
    if panels:
        files.append('cuts/roompanels.spv')
    if openings:
        files.append('cuts/roomopenings.spv')
    if fixed:
        files.append('cuts/roomstaticbounce.spv')
    folder = root/room
    scene = material_scene(folder)
    key = hashlib.sha256((gpu + api + scene).encode())
    for path in [build/name for name in files] + [Path(__file__),Path(__file__).with_name('room_shutter.py')]:
        key.update(hashlib.sha256(path.read_bytes()).digest())
    for line in scene.splitlines():
        parts = line.split()
        if parts and parts[0] in ('obj','albedo-map'):
            stat = (folder/parts[2]).stat()
            key.update(f'{stat.st_size}:{stat.st_mtime_ns};'.encode())
    return key.hexdigest()


def render(room, api, candidate, capture=None, still=False, panels=False, openings=False, fixed=False):
    if still:
        # Compare to the previous accepted pipeline, including Bathroom fallback.
        options = (dict(dxr_profile=not candidate) if api=='dxr' else
                   dict(variant='roomtrim' if room=='bathroom' else 'roomprofile',ray_only=True,batches=9))
        return native(room,api,'roomhq',32 if api=='dxr' else 6,
                      **options,still=candidate or (openings and room=='kitchen'),
                      panels=(panels and candidate) or (openings and room=='kitchen'),
                      openings=(openings and candidate) or (fixed and room=='kitchen'),
                      fixed_bounce=fixed and candidate,capture=capture)[0]
    options = (dict(dxr_profile=candidate) if api=='dxr' else
               dict(variant='roomprofile' if candidate else 'roomtrim',ray_only=True,batches=9))
    return native(room,api,'roomhq',32 if api=='dxr' else 6,**options,capture=capture)[0]


def error(a,b):
    delta = a-b
    if not np.isfinite(delta).all():
        raise ValueError('nonfinite HDR')
    def down(x):
        return display(x.reshape(1080,2,1920,2,3).mean(axis=(1,3))).astype(np.int16)
    rgb = down(a)-down(b)
    return dict(max_abs=float(np.max(np.abs(delta))),
                rmse=float(np.mean(np.square(delta,dtype=np.float64))**.5),
                rgb_max=int(np.max(np.abs(rgb))), changed_pixels=int(np.any(rgb!=0,axis=2).sum()))


def warm_ms(row):
    frames = ([s[0] for s in row['dxr_samples']] if row['api']=='dxr'
              else row['batch_ms'])
    if len(frames)!=(32 if row['api']=='dxr' else 9) or not all(0<t<1e6 for t in frames):
        raise ValueError('invalid timings')
    return median(frames[2:])


def decide(rows, errors, exact):
    if len(rows)!=4 or len({(r['room'],r['api']) for r in rows})!=1:
        raise ValueError('expected one ABBA series')
    times = [warm_ms(row) for row in rows]
    matches = len({r['sha256'] for r in rows})==1
    stable = rows[0]['sha256']==rows[3]['sha256'] and rows[1]['sha256']==rows[2]['sha256']
    close = errors['max_abs']<=.0002 and errors['rmse']<=.000001 and errors['rgb_max']<=1
    wins = stable and (matches or (not exact and close)) and times[1]<.98*times[0] and times[2]<.98*times[3]
    # Charge all training launches, not just timed GPU samples. Estimate only.
    training_s=sum(r.get('wall_s',0) for r in rows)
    saving=median(times[::3])-median(times[1:3])
    amortization=math.ceil(training_s*1000/saving) if wins and saving>0 else None
    return dict(training_s=training_s,break_even_frames=amortization,profile=wins, identical=matches, medians_ms=times,
                baseline_ms=median(times[::3]), candidate_ms=median(times[1:3]))


def run(room, api, train, exact=False, still=False, panels=False, max_reuse=None, openings=False, fixed=False):
    if fixed:
        openings=True
    if openings:
        panels=True
        exact=True
    if panels:
        if api!='vulkan':
            raise ValueError('panels require Vulkan')
        still=True
    prefix=f'{room}-{api}' + ('-fixed' if fixed else '-openings' if openings else '-panels' if panels else '-still' if still else '')
    path = dest/f'{prefix}-policy.json'
    key = fingerprint(room,api,still,panels,openings,fixed)
    if not train and path.exists():
        policy = json.loads(path.read_text())
        uses=policy.get('uses',0)
        if policy.get('key')==key and (max_reuse is None or uses<max_reuse):
            decision = decide(policy['rows'],policy['errors'],exact)
            choice = decision['profile']
            row = render(room,api,choice,still=still,panels=panels,openings=openings,fixed=fixed)
            if row['sha256']==policy['rows'][int(choice)]['sha256']:
                policy['uses']=uses+1
                path.write_text(json.dumps(policy,indent=2))
                # Only the selected pipeline was observed. Do not infer the other cost.
                reference=decision['candidate_ms' if choice else 'baseline_ms']
                observed=warm_ms(row)
                return dict(reused=True,profile=choice,ms=row['ms'],uses=uses+1,
                            warm_ms=observed,relative_to_training=observed/reference)
            # Unexpected HDR changes invalidate the learned choice.
            path.unlink()
            render(room,api,False,still=still,panels=panels,openings=openings,fixed=fixed)
            return dict(reused=False,profile=False,invalidated=True)
    rows = []
    for i, candidate in enumerate((False,True,True,False)):
        name = dest/f'{prefix}-history{i}'
        rows.append(render(room,api,candidate,name.with_suffix('.npy') if i<2 else None,still=still,panels=panels,openings=openings,fixed=fixed))
        shutil.copyfile(dest/f'{room}-{api}-roomhq.png',name.with_suffix('.png'))
    errors = error(*(np.load(dest/f'{prefix}-history{i}.npy',mmap_mode='r') for i in (0,1)))
    decision = decide(rows, errors, exact)
    if fingerprint(room,api,still,panels,openings,fixed)!=key:
        raise RuntimeError('inputs changed during profiling')
    path.write_text(json.dumps(dict(key=key,rows=rows,errors=errors,decision=decision),indent=2))
    if decision['profile']:
        shutil.copyfile(dest/f'{prefix}-history1.png',dest/f'{room}-{api}-roomhq.png')
    return decision


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('room',choices=['bathroom','kitchen'])
    parser.add_argument('api',choices=['dxr','vulkan'])
    parser.add_argument('--train',action='store_true')
    parser.add_argument('--exact',action='store_true',help='require identical linear HDR hashes')
    parser.add_argument('--still',action='store_true',help='compare with the previous accepted static-room profile')
    parser.add_argument('--panels',action='store_true',help='test static Vulkan panel occlusion against the previous profile')
    parser.add_argument('--openings',action='store_true',help='compare Vulkan openings with the previous choice, requiring identical HDR')
    parser.add_argument('--fixed',action='store_true',help='static pinhole sample reuse with an exact HDR gate')
    parser.add_argument('--max-reuse',type=int,help='retrain after this many cached launches, even if inputs have not changed')
    args=parser.parse_args()
    if args.max_reuse is not None and args.max_reuse<0:
        parser.error('max-reuse must be nonnegative')
    print(run(args.room,args.api,args.train,args.exact,args.still,args.panels,args.max_reuse,args.openings,args.fixed))
