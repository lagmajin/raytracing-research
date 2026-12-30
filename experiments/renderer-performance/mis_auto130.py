"""Persistent scene/GPU MIS selection for dedicated DXR and Vulkan experiment builds."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

import numpy as np
from mis130_render import render, read_pfm


def digest(path):
    with path.open('rb') as f:
        h=hashlib.sha256()
        for block in iter(lambda:f.read(1048576),b''):
            h.update(block)
        return h.hexdigest()


def key_for(api, room, gpu):
    paths=set()
    for scene in (room/(room.name+'.rt'),room/'small.rt'):
        paths.add(scene)
        for line in scene.read_text().splitlines():
            words=line.split()
            if not words or words[0].startswith('#'):
                continue
            if words[0] in ('obj','albedo-map'):
                paths.add(room/words[2])
            elif words[0] not in ('camera','size','quad','material'):
                raise ValueError('unsupported scene dependency: '+words[0])
    build=Path('build-hybrid-preview-'+api)
    dx=api=='dxr'
    paths.add(build/'Release'/('rt_dxr.exe' if dx else 'rt_nri_vk_gbuffer_probe.exe'))
    if not dx:
        paths.update((build/'nri-shaders').glob('nri_gbuffer.*.spv'))
    paths.add(Path(shutil.which('dxc' if dx else 'glslangValidator')))
    paths.update([Path(__file__),Path(__file__).with_name('mis130_render.py'),
                  Path(__file__).with_name('live_temporal.py')])
    for directory in ('include','shaders'):
        paths.update(p for p in Path(directory).rglob('*') if p.is_file())
    h=hashlib.sha256((api+gpu).encode())
    for path in sorted(paths):
        h.update(path.as_posix().encode()+b'\0'+digest(path).encode())
    return h.hexdigest()


def modes(k):
    fit=[f'-DRT_MIS_BALANCE_256={k}']
    bound=['-DRT_DISTANCE_WITNESS=1']
    return dict(base=[],bound=bound,mis=fit,both=bound+fit)


def score(times):
    # Median of eight-frame means retains slow frames inside their blocks.
    a=np.asarray(times).reshape(-1,8)
    return float(np.median(a.mean(axis=1)))


def choose(rows):
    def group(name):
        return [r for r in rows if r['mode']==name]
    base=group('base')
    best='base'
    limit=1.0
    for name in ('bound','mis','both'):
        pair=group(name)
        ratio=[score(x['ms'])/score(y['ms']) for x,y in zip(pair,base)]
        if len(pair)!=2 or len({x['sha256'] for x in pair})!=1:
            continue
        if any(x['mse']>y['mse'] or x['max_abs']>y['max_abs']*1.001 for x,y in zip(pair,base)):
            continue
        if name=='bound' and pair[0]['sha256']!=base[0]['sha256']:
            continue
        if name=='both' and pair[0]['sha256']!=group('mis')[0]['sha256']:
            continue
        value=float(np.mean(ratio))
        if max(ratio)<=1.01 and value<min(.99,limit):
            best,limit=name,value
    return best


def load_profile(folder):
    try:
        obj=json.loads((folder/'selection.json').read_text())
        k=obj['coeff']
        if type(k) is not int or not 0<=k<=256 or obj['mode'] not in modes(k):
            return None
        if obj['key']!=folder.name:
            return None
        for name in ('base',obj['mode']):
            if digest(folder/(name+'.bin'))!=obj['hashes'][name]:
                return None
        return obj
    except (OSError,ValueError,KeyError,TypeError):
        return None


def run(args,api,gpu):
    start=time.perf_counter()
    folder=args.cache/key_for(api,args.room,gpu)
    folder.mkdir(parents=True,exist_ok=True)
    obj=load_profile(folder)
    hit=obj is not None
    def draw(tag,flags,small=False,binary=None):
        return render(api,args.room,args.out,tag,flags,small,binary=binary,frames=48,warmup=12)
    if not hit:
        ref=read_pfm(args.pilot_reference/f'{api}-0.pfm')
        p=draw('pilot-power',[],True)[0]
        delta=draw('pilot-balance',['-DRT_MIS_BALANCE_256=256'],True)[0]-p
        k=int(round(256*np.clip(np.sum((ref-p)*delta)/max(1e-30,np.sum(delta*delta)),0,1)))
        ref=read_pfm(args.reference/f'{api}-0.pfm')
        rows=[]
        variants=modes(k)
        for j,name in enumerate(list(variants)+list(reversed(variants))):
            binary=folder/(name+'.bin')
            if j<len(variants):
                binary.unlink(missing_ok=True)
            a,ready,times,h=draw(f'tune{j}-{name}',variants[name],binary=binary)
            assert a.shape==ref.shape
            rows.append(dict(mode=name,ms=times,sha256=h,setup_s=ready,
                             mse=float(np.mean((a-ref)**2)),max_abs=float(np.max(abs(a-ref)))))
            print(api,name,score(times),rows[-1]['mse'],flush=True)
        obj=dict(key=folder.name,mode=choose(rows),coeff=k,rows=rows,
                 hashes={n:digest(folder/(n+'.bin')) for n in variants})
        tmp=folder/'pending.json'
        tmp.write_text(json.dumps(obj))
        tmp.replace(folder/'selection.json')
    elapsed=time.perf_counter()-start
    info=dict(api=api,hit=hit,selection_s=elapsed,mode=obj['mode'],coeff=obj['coeff'])
    print(info,flush=True)
    (args.out/f'{api}-selection.json').write_text(json.dumps(info))
    if not hit and args.tune_only:
        return
    selected=obj['mode']
    order=[selected,'base','base',selected] if args.verify else [selected]
    for i,name in enumerate(order):
        a,ready,times,h=draw(f'check{i}-{name}',modes(obj['coeff'])[name],binary=folder/(name+'.bin'))
        expected=next(r for r in obj['rows'] if r['mode']==name)
        if h!=expected['sha256']:
            raise RuntimeError('cached rendering differs from tuning image')
        row=dict(api=api,mode=name,run=i,ms=times,score=score(times),ready_s=ready,
                 sha256=h,mse=expected['mse'])
        with (args.out/'validation.jsonl').open('a') as f:
            print(json.dumps(row),file=f)
        print(api,name,score(times),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=Path)
    parser.add_argument('--api',choices=['dxr','vulkan','both'],default='both')
    parser.add_argument('--room',type=Path,default=Path('out/interiors/kitchen'))
    parser.add_argument('--reference',type=Path,default=Path('out/grad130-full'))
    parser.add_argument('--pilot-reference',type=Path,default=Path('out/grad130'))
    parser.add_argument('--cache',type=Path,default=Path('out/mis-profiles'))
    parser.add_argument('--verify',action='store_true')
    parser.add_argument('--tune-only',action='store_true')
    args=parser.parse_args()
    args.out.mkdir(exist_ok=False)
    gpu=subprocess.check_output(['nvidia-smi','--query-gpu=name,uuid,driver_version',
                                 '--format=csv,noheader'],text=True).strip()
    if not gpu or len(gpu.splitlines())!=1:
        raise RuntimeError('requires a single NVIDIA adapter')
    for api in (('dxr','vulkan') if args.api=='both' else [args.api]):
        target=Path('build-hybrid-preview-dxr/pathtrace.dxil.checker.local.policy')
        backup=args.out/'original.policy'
        if api=='dxr':
            target.rename(backup)
        try:
            run(args,api,gpu)
        finally:
            if api=='dxr':
                backup.replace(target)


if __name__=='__main__':
    main()
