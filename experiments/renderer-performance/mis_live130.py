"""Resident MIS selection for static, opaque Kitchen-style scenes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import subprocess
import time
import threading

import numpy as np
from live_temporal import command,update
from mis_auto130 import digest,key_for,modes,read_pfm

names=('base','bound','mis','both')


def compile_one(api,path,flags):
    defines=['-DRT_TRANSPORT_POLICY=1',*flags]
    cmd=(['dxc','-T','cs_6_5','-E','main','-O3','-DRT_CHECKER=1','-DRT_LOCAL_CLOTH=1',
          *defines,'-Fo',path,'shaders/pathtrace.hlsl'] if api=='dxr' else
         ['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',*defines,
          'shaders/nri_hybrid_direct_shadow.comp','-o',path])
    subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)


@contextmanager
def session(api,args,files,label,small=False,pending=None,recording=None):
    single_shader=len(files)==1 and pending is None
    build=Path('build-hybrid-preview-'+api)
    image=args.out/f'{api}-{label}.pfm'
    cmd=command(api,build,args.room,image,'--interactive')
    if getattr(args,'scene_file',None):
        cmd[1]=args.scene_file
    if small:
        cmd[1]=args.room/'small.rt'
    if api=='dxr':
        cmd[3]=str(getattr(args,'walks',2))
        cmd[4]='307' if small else str(getattr(args,'seed',42))
        cmd.append('--transport-policy')
    else:
        if getattr(args,'triangles',False):
            cmd.append('--triangle-queries')
        cmd[7]=files[0]
        files=files[1:]
        cmd[cmd.index('--area-samples')+1]=str(getattr(args,'area',4))
        cmd[cmd.index('--indirect-samples')+1]=str(getattr(args,'walks',2))
        cmd+=['--direct-mode','full-ray','--mis']
    if pending is not None:
        cmd.append('--mis-pending')
    for f in files:
        cmd+=['--mis-shader',f]
    with image.with_suffix('.log').open('w') as log, subprocess.Popen(
            cmd,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log) as proc:
        try:
            if pending is not None:
                pending()
                print('mis_ready',file=proc.stdin,flush=True)
            if recording is not None:
                for line in proc.stdout:
                    if line.startswith('mis_build_recording'):
                        recording.set()
                        break
                    if line.startswith('view_ready'):
                        raise RuntimeError('rebuild Vulkan renderer for staged startup')
                else:
                    raise RuntimeError('Vulkan pilot stopped before AS build')
            update(proc)
            def frame(slot,save=False,pose=None):
                op='view' if save else 'trace'
                if pose is not None:
                    op=('rotate' if save else 'rotate-trace')+' '+' '.join(map(str,pose))
                else:
                    op+=' 0 0 0'
                before=time.perf_counter()
                stats=update(proc,op if single_shader and slot==0 else f'variant {slot} {op}')
                t=stats[0]
                observe=getattr(args,'observe',None)
                if observe is not None and not save:
                    observe(t,stats[1],(time.perf_counter()-before)*1000)
                if not 0<t<60000:
                    raise RuntimeError('invalid timestamp')
                return read_pfm(image) if save else t
            def batch(slot,poses):
                # Queue only a small bounded group so neither pipe can fill.
                if not 1<=len(poses)<=16:
                    raise ValueError('expected 1-16 poses')
                lines=[f'variant {slot} rotate-trace '+' '.join(map(str,p)) for p in poses]
                proc.stdin.write('\n'.join(lines)+'\n')
                proc.stdin.flush()
                return [update(proc)[:2] for _ in lines]
            frame.batch=batch
            frame.pid=proc.pid
            yield frame
        finally:
            if proc.poll() is None:
                print('quit',file=proc.stdin,flush=True)
    if proc.returncode:
        raise RuntimeError('renderer failed')


def select(blocks,eligible,current):
    # Alternate order to limit drift. Require gains in the median and
    # the mean of per-block medians, with no substantial tail regression.
    medians={i:np.median(b,axis=1) for i,b in blocks.items()}
    anchor=medians[current]
    best,limit=current,.99
    for i in eligible:
        ratio=medians[i]/anchor
        if (np.median(blocks[i])<.99*np.median(blocks[current])
            and np.percentile(blocks[i],95)<=1.05*np.percentile(blocks[current],95)
            and np.mean(ratio)<limit and np.count_nonzero(ratio<1)>len(ratio)/2):
            best,limit=i,np.mean(ratio)
    return best


def measure(frame,slots,rounds,n):
    blocks={i:[] for i in slots}
    for j in range(rounds):
        for i in (slots if j%2==0 else slots[::-1]):
            blocks[i].append([frame(i) for _ in range(n)])
    return blocks


def fit(api,args,folder):
    with ThreadPoolExecutor(max_workers=4) as pool:
        def submit(tag,flags):
            path=folder/(tag+'.bin')
            return pool.submit(compile_one,api,path,flags)
        extra=[] if api=='dxr' else ['-DRT_AREA_TEST_SEED=307']
        pilots=[submit('pilot0',extra),submit('pilot1',extra+['-DRT_MIS_BALANCE_256=256'])]
        jobs=[submit(n,modes(0)[n]) for n in names[:2]]
        ref=read_pfm(args.pilot_reference/f'{api}-0.pfm')
        for job in pilots:
            job.result()
        with session(api,args,[folder/'pilot0.bin',folder/'pilot1.bin'],'pilot',True) as frame:
            p=frame(0,True)
            d=frame(1,True)-p
        k=int(round(256*np.clip(np.sum((ref-p)*d)/max(1e-30,np.sum(d*d)),0,1)))
        jobs.extend(submit(n,modes(k)[n]) for n in names[2:])
        for job in jobs:
            job.result()
    return k


def profile(folder):
    try:
        p=json.loads((folder/'live.json').read_text())
        if (p['key']==folder.name and p['selected'] in p['eligible'] and
            0 in p['eligible'] and all(type(i)==int and i in range(4) for i in p['eligible'])
            and all(digest(folder/(n+'.bin'))==p['hashes'][n] for n in names)):
            return p
    except (OSError,ValueError,KeyError,TypeError):
        pass
    return None


def monitor(frame,p,count):
    current=p['selected']
    anchor=p['median']
    streak=cooldown=0
    log=[]
    # Never change the validated image in response to clock/load changes.
    quality=p['quality']
    slots=[current]+[i for i in p['eligible'] if i!=current and quality[i]['sha']==quality[current]['sha']][:1]
    audit=None
    for _ in range(count):
        row=dict(slot=current)
        if audit is not None:
            order=slots if len(audit[current])%2==0 else slots[::-1]
            samples=[]
            row['slots']=[]
            for i in order:
                block=[frame(i) for _ in range(12//len(slots))]
                samples.extend(block)
                row['slots'].extend([i]*len(block))
                audit[i].append(block)
            # Four windows of ordinary frames, never an extra dispatch.
            if len(audit[current])==4:
                t=time.perf_counter()
                current=select(audit,slots,current)
                anchor=float(np.median(audit[current]))
                row.update(selected=current,decision_ms=1000*(time.perf_counter()-t))
                audit=None
                cooldown=12
        else:
            samples=[frame(current) for _ in range(12)]
            med=float(np.median(samples))
            cooldown=max(0,cooldown-1)
            streak=streak+1 if abs(med/anchor-1)>.12 else 0
            if not cooldown and streak>=2 and len(slots)>1:
                audit={i:[] for i in slots}
                row['audit']=True
                streak=0
        row['ms']=samples
        log.append(row)
    return current,log


@contextmanager
def prepared(api,args,folder,p,start):
    files=[folder/(n+'.bin') for n in names]
    if p or not args.motion or args.serial or (api=='vulkan' and not args.overlap_vk):
        k=p['coeff'] if p else fit(api,args,folder)
        ready=time.perf_counter()-start
        with session(api,args,files,'live') as frame:
            yield frame,k,ready
        return
    # Vulkan reads the base SPIR-V before scene setup. Only delay siblings.
    # DXR can start loading before even the first DXIL is available.
    with ThreadPoolExecutor(max_workers=4) as pool:
        extra=[] if api=='dxr' else ['-DRT_AREA_TEST_SEED=307']
        pilots=[folder/f'pilot{i}.bin' for i in range(2)]
        jobs=[pool.submit(compile_one,api,files[i],modes(0)[names[i]]) for i in range(2)]
        pilot_jobs=[pool.submit(compile_one,api,f,extra+[f'-DRT_MIS_BALANCE_256={i*256}']
                                 if i else extra) for i,f in enumerate(pilots)]
        if api=='vulkan':
            jobs[0].result()
        timeline={}
        recording=threading.Event() if api=="vulkan" else None
        def finish():
            nonlocal k
            timeline['pilot_begin']=time.perf_counter()-start
            ref=read_pfm(args.pilot_reference/f'{api}-0.pfm')
            def wait_pilot():
                for job in pilot_jobs:
                    job.result()
            if api=='vulkan':
                pilot_jobs[0].result()
            with session(api,args,pilots,'pilot',True,pending=wait_pilot,recording=recording) as pilot:
                timeline['pilot_ready']=time.perf_counter()-start
                power=pilot(0,True)
                delta=pilot(1,True)-power
                k=int(round(256*np.clip(np.sum((ref-power)*delta)/max(1e-30,np.sum(delta*delta)),0,1)))
                jobs.extend(pool.submit(compile_one,api,files[i],modes(k)[names[i]]) for i in (2,3))
            for job in jobs:
                job.result()
            timeline['binary_ready']=time.perf_counter()-start
        k=None
        pending=finish
        if recording is not None:
            task=pool.submit(finish)
            while not recording.wait(.05):
                if task.done():
                    task.result()
                    raise RuntimeError('missing pilot build notification')
            pending=task.result
        timeline['main_started']=time.perf_counter()-start
        with session(api,args,files,'live',pending=pending) as frame:
            timeline['main_ready']=time.perf_counter()-start
            (args.out/f'{api}-timeline.json').write_text(json.dumps(timeline))
            yield frame,k,timeline['binary_ready']


def motion_only(api,args,gpu,start):
    from moving_policy130 import drive
    # No fitted estimator is eligible during motion. Keep a generic reference
    # in the same process and specialize only the candidate.
    specialize=api=='dxr' or args.experimental_vk_single
    folder=args.cache/key_for(api,args.room,gpu+'motion-only'+str((specialize,args.triangles,args.route_secondary))+digest(Path(__file__)))
    folder.mkdir(parents=True,exist_ok=True)
    files=[folder/(name+'.bin') for name in names[:2]]
    manifest=folder/'motion.json'
    def hashes():
        return [digest(f) for f in files]
    try:
        saved=json.loads(manifest.read_text())
        quality=saved['quality']
        hit=(saved['hashes']==hashes() and len(quality)==2 and
             all(len(row['sha'])==64 for row in quality))
    except (OSError,ValueError,KeyError,TypeError):
        hit=False
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs=[]
        if not hit:
            flags=['-DRT_TRIANGLE_QUERY=1'] if args.triangles else modes(0)['bound']
            if args.route_secondary:
                flags.append('-DRT_ROUTE_SECONDARY=1')
            if specialize:
                flags.append('-DRT_MOTION_SINGLE=1')
            baseline=[]
            if api=='vulkan' and args.triangles and not (specialize or args.route_secondary):
                # Isolate strip scheduling from the triangle traversal choice.
                baseline=flags.copy()
                flags.append('-DRT_ROOM_STRIP=32u')
            for f,flags in zip(files,[baseline,flags]):
                jobs.append(pool.submit(compile_one,api,f,flags))
            if api=='vulkan':
                jobs[0].result()
        def finish():
            for job in jobs:
                job.result()
        with session(api,args,files,'live',pending=finish if jobs else None) as frame:
            loaded=time.perf_counter()-start
            if not hit:
                quality=[dict(sha=hashlib.sha256(frame(i,True).tobytes()).hexdigest()) for i in range(2)]
                tmp=manifest.with_suffix('.tmp')
                tmp.write_text(json.dumps(dict(hashes=hashes(),quality=quality)))
                tmp.replace(manifest)
            ready=time.perf_counter()-start
            policy=dict(selected=0,eligible=[0,1],quality=quality)
            result=dict(api=api,hit=hit,loaded=loaded,ready=ready,quality=quality,
                        motion=drive(frame,args,api,policy))
            (args.out/f'{api}.json').write_text(json.dumps(result))
            print(api,hit,loaded,ready,quality[0]==quality[1],flush=True)


def run(api,args,gpu):
    start=time.perf_counter()
    if args.motion and not (args.serial or args.overlap_vk or args.train_static):
        return motion_only(api,args,gpu,start)
    key=key_for(api,args.room,gpu+digest(Path(__file__)))
    folder=args.cache/key
    folder.mkdir(parents=True,exist_ok=True)
    p=profile(folder)
    hit=p is not None
    with prepared(api,args,folder,p,start) as (frame,k,ready):
        if not hit:
            ref=read_pfm(args.reference/f'{api}-0.pfm')
            quality=[]
            for slot in range(4):
                a=frame(slot,True)
                assert a.shape==ref.shape
                quality.append(dict(sha=hashlib.sha256(a.tobytes()).hexdigest(),
                                    mse=float(np.mean((a-ref)**2)),peak=float(np.max(abs(a-ref)))))
            eligible=[0]
            for i in (1,2,3):
                if (quality[i]['mse']<=quality[0]['mse'] and quality[i]['peak']<=1.001*quality[0]['peak']
                    and (i==2 or quality[i]['sha']==quality[i-1]['sha'])):
                    eligible.append(i)
            # Let the GPU leave startup clocks before the first timed round.
            for _ in range(4):
                for i in eligible:
                    frame(i)
            blocks=measure(frame,eligible,6,8)
            selected=select(blocks,eligible,0)
            p=dict(key=key,coeff=k,selected=selected,eligible=eligible,quality=quality,
                   median=float(np.median(blocks[selected])),blocks=blocks,
                   hashes={n:digest(folder/(n+'.bin')) for n in names})
            tmp=folder/'pending.json'
            tmp.write_text(json.dumps(p))
            tmp.replace(folder/'live.json')
        elapsed=time.perf_counter()-start
        print(api,hit,ready,elapsed,p['coeff'],names[p['selected']],flush=True)
        result=dict(api=api,hit=hit,prepare=ready,ready=elapsed,mode=p['selected'],
                    coeff=p['coeff'],quality=p['quality'],training=p['blocks'] if not hit else None)
        if hit:
            for _ in range(12):
                frame(p['selected'])
        if args.motion:
            from moving_policy130 import drive
            result['motion']=drive(frame,args,api,p)
            (args.out/f'{api}.json').write_text(json.dumps(result))
            return
        current,history=monitor(frame,p,args.windows)
        result.update(history=history,final=current)
        if args.verify:
            for slot in set([0,current]):
                a=frame(slot,True)
                assert hashlib.sha256(a.tobytes()).hexdigest()==p['quality'][slot]['sha']
                for suffix in (['base','auto'] if not current else ['auto' if slot else 'base']):
                    (args.out/f'{api}-{suffix}.pfm').write_bytes((args.out/f'{api}-live.pfm').read_bytes())
            # Also retain the previous policy for a paired regression check.
            previous=1 if api=='dxr' else 2
            slots=list(dict.fromkeys([0,current,previous]))
            result['validation']=measure(frame,slots,12,16)
        (args.out/f'{api}.json').write_text(json.dumps(result))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=Path)
    parser.add_argument('--room',type=Path,default=Path('out/interiors/kitchen'))
    parser.add_argument('--cache',type=Path,default=Path('out/live-profiles'))
    parser.add_argument('--reference',type=Path,default=Path('out/grad130-full'))
    parser.add_argument('--pilot-reference',type=Path,default=Path('out/grad130'))
    parser.add_argument('--windows',type=int,default=16)
    parser.add_argument('--experimental-vk-single',action='store_true',help='Force slower Vulkan overwrite specialization for comparison')
    parser.add_argument('--train-static',action='store_true',help='Also prepare learned static MIS variants during motion')
    parser.add_argument('--triangles',action='store_true',help='Kitchen triangle-only traversal candidate')
    parser.add_argument('--route-secondary',action='store_true',help='Kitchen GPU routing with unbounded miss retry')
    parser.add_argument('--motion',action='store_true')
    parser.add_argument('--overlap-vk',action='store_true',help='Experimental overlapping Vulkan startup (higher Kitchen latency)')
    parser.add_argument('--serial',action='store_true')
    parser.add_argument('--verify',action='store_true')
    parser.add_argument('--api',choices=['dxr','vulkan','both'],default='both')
    args=parser.parse_args()
    if args.triangles or args.route_secondary:
        if (not args.motion or args.serial or args.overlap_vk or args.train_static or
            args.room.resolve()!=Path('out/interiors/kitchen').resolve()):
            parser.error('Kitchen traversal candidates require motion-only setup')
    args.out.mkdir(exist_ok=False)
    gpu=subprocess.check_output(['nvidia-smi','--query-gpu=name,uuid,driver_version','--format=csv,noheader'],text=True).strip()
    if not gpu or len(gpu.splitlines())!=1:
        raise RuntimeError('requires a single NVIDIA adapter')
    for api in (('dxr','vulkan') if args.api=='both' else [args.api]):
        run(api,args,gpu)
