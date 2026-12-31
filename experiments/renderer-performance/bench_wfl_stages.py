"""Studio timing diagnostics and matched resident runs, Windows WDDM."""
from pathlib import Path
from types import SimpleNamespace
import json
import re
import statistics
import subprocess
import sys
import time
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
from render import command, read_pfm
import ctypes as ct

def wait_peak(proc,loads):
    """Sample WDDM dedicated usage across this process's adapters."""
    pdh=ct.WinDLL('pdh')
    query,counter=ct.c_void_p(),ct.c_void_p()
    class Item(ct.Structure):
        _fields_=[('name',ct.c_wchar_p),('status',ct.c_uint32),('value',ct.c_int64)]
    if pdh.PdhOpenQueryW(None,0,ct.byref(query)):raise OSError('PDH query failed')
    try:
        key=r'\GPU Process Memory(*)\Dedicated Usage'
        if pdh.PdhAddEnglishCounterW(query,key,0,ct.byref(counter)):raise OSError(key)
        buf=ct.create_string_buffer(262144)
        prefix=f'pid_{proc.pid}_'
        engines=ct.c_void_p()
        monitor=not pdh.PdhAddEnglishCounterW(query,r'\GPU Engine(*)\Utilization Percentage',0,ct.byref(engines))
        last=0
        peak=0
        while proc.poll() is None:
            size,n=ct.c_uint32(len(buf)),ct.c_uint32()
            if not pdh.PdhCollectQueryData(query) and not pdh.PdhGetFormattedCounterArrayW(
                    counter,0x400,ct.byref(size),ct.byref(n),buf):
                items=ct.cast(buf,ct.POINTER(Item))
                peak=max(peak,sum(items[j].value for j in range(n.value)
                                   if items[j].status<=1 and items[j].name.startswith(prefix)))
            if monitor and time.monotonic()-last>.09:
                last=time.monotonic()
                size,n=ct.c_uint32(len(buf)),ct.c_uint32()
                if not pdh.PdhGetFormattedCounterArrayW(engines,0x400,ct.byref(size),ct.byref(n),buf):
                    items=ct.cast(buf,ct.POINTER(Item))
                    pairs=[(items[j].name,items[j].value) for j in range(n.value)
                           if items[j].status<=1 and items[j].value and items[j].name]
                    own=[(v,k.split('_luid_',1)[-1]) for k,v in pairs if k.startswith(prefix)]
                    if own:
                        busy,engine=max(own)
                        other=sum(v for k,v in pairs if not k.startswith(prefix) and k.endswith(engine))
                        loads.append([busy,other])
            time.sleep(.01)
        if not peak:raise RuntimeError('No process GPU memory samples')
        return peak
    finally:
        pdh.PdhCloseQuery(query)

scene=Path(sys.argv[1]).resolve(strict=True)
out=Path(sys.argv[2])
out.mkdir(exist_ok=True,parents=True)
if sys.argv[3] not in ('stages','resident') or sys.argv[4:5] not in (['base'],['auto'],['selected']):
    raise ValueError('Expected scene directory stages|resident base [variants...]')
stages=sys.argv[3]=='stages'
modes=sys.argv[4:]
calibrate=modes[-1:] == ['--calibrate']
if calibrate:
    modes.pop()
    if stages or modes[0]!='selected' or any(m not in ('selected','rotate','oriented2','oriented','oriented8','oriented16','oriented32','oriented64','guided','adaptive') and not re.fullmatch('leaf(512|1024|2048|4096|8192|16384|32768)',m) for m in modes):
        raise ValueError('Calibration requires resident selected and leaf sizes or rotated bundles')
import os
target=os.environ.get('BENCH_API','both')
if target not in ('both','dxr','vulkan'):raise ValueError('Unknown API')
for api in ('dxr','vulkan'):
    if target not in ('both',api):continue
    records=[]
    for i,mode in enumerate(modes):
        prefix=out/f'{api}-{i}-{mode}'
        film=prefix.with_suffix('.pfm')
        a=SimpleNamespace(scene=scene,build=None,backend=api,guides=None,spp=12,seed=42,depth=4,
            gpu_memory='auto',scene_memory='auto')
        if mode in ('transmit','knots','tau16','tau10','light','tau16-light','tau-safe','shared-dsm','bundle','pixel','stable','bundle-stable','axis','axis-stable','direct-cell','optical'):
            a.fiber_shadow=mode
        if mode in ('selected','calibrated'):a.fiber_shadow='auto'
        if mode=='calibrated':a.fiber_blas='auto'
        if re.fullmatch(r'density(2048|8192|16384)',mode):
            a.fiber_blas='density'
            a.fiber_leaf=int(mode[7:])
            a.fiber_shadow='auto'
        if mode in ('obb-lite','density-obb-lite','obb-lite-count'):
            a.fiber_blas='density' if mode.startswith('density') else 'spatial'
            a.fiber_shadow='obb-lite-stable' if api=='dxr' else 'obb-lite'
            if mode.endswith('-count'):
                a.fiber_shadow='obb-lite-count'
        if mode in ('obb','density','density-obb','obb-count','density-obb-count'):
            a.fiber_blas='density' if mode.startswith('density') else 'spatial'
            a.fiber_shadow='auto'
            if 'obb' in mode:
                a.fiber_shadow='obb-stable' if api=='dxr' else 'obb'
            if mode.endswith('-count'):
                a.fiber_shadow='obb-count'
        if mode.startswith('leaf'):
            a.fiber_blas='spatial'
            a.fiber_shadow='auto'
            a.fiber_leaf=int(mode[4:])
        if mode.startswith('forest'):
            a.fiber_blas='contiguous' if 'linear' in mode else 'spatial'
            a.fiber_shadow={'forest':'auto','forest-linear':'auto','forest-linear-optical':'optical','forest-optical':'optical','forest-axis':'axis','forest-axis-stable':'axis-stable'}[mode]
        if mode.startswith('compare-'):
            a.fiber_blas={'compare-linear':'contiguous','compare-spatial':'spatial','compare-single':'single'}[mode]
            a.fiber_shadow='compare-hits'
        frame_mode=mode.removesuffix('-count')
        framed=frame_mode in ('directions','rotate','oriented','oriented2','oriented8','oriented16','oriented32','oriented64','guided','adaptive')
        if framed:
            a.fiber_blas=frame_mode
            a.fiber_shadow='obb-count' if mode.endswith('-count') else 'auto'
        study=mode.removeprefix('fine-').removeprefix('local-').removeprefix('dense-')
        interval=study in ('bracket','bracket-wide','bracket-count','wide-count','reference-count')
        if interval:
            a.fiber_blas='oriented16' if mode.startswith('fine-') else 'oriented8'
            if mode.startswith('local-'):a.fiber_blas='adaptive'
            if mode.startswith('dense-'):a.fiber_blas='oriented32'
            a.fiber_shadow=('stable-count' if api=='dxr' else 'full-count') if study=='reference-count' else study
        if mode=='pilot':
            a.fiber_blas='oriented32'
            a.fiber_shadow='traffic-stable' if api=='dxr' else 'traffic'
        if mode in ('plan-reference-count','max-reference-count'):
            interval=True
            a.fiber_blas='guided' if mode.startswith('plan-') else 'oriented64'
            a.fiber_shadow='stable-count' if api=='dxr' else 'full-count'
        queue=mode in ('queue-base','packed-queue','direct-queue','profile-queue','shadow-queue')
        sweep=re.fullmatch(r'(base|packed|shadow)(1024|2048|4096|8192|16384)',mode)
        wrap=mode in ('wrap','wrap-packed','wrap-link','wrap-depth')
        if wrap:
            assert api=='vulkan'
            queue=True
        flat=mode in ('flat','flat-rr')
        if flat:assert api=='vulkan'
        if flat or mode=='diffuse-rr':queue=True
        if queue:
            a.fiber_blas=os.environ.get('BENCH_LAYOUT_'+api.upper(),'oriented64')
            a.fiber_plan=os.environ.get('BENCH_PLAN_'+api.upper())
            a.fiber_shadow=('diffuse-rr' if mode=='flat-rr' else 'auto' if mode=='flat' else
                            'packed-queue' if mode=='wrap-packed' else
                            'auto' if wrap or mode=='queue-base' else mode)
        if mode in ('queue-link','queue-depth'):
            assert api=='vulkan'
            queue=True
            a.fiber_blas='oriented64'
            a.fiber_shadow='auto'
        if sweep:
            queue=True
            a.fiber_blas='oriented64'
            a.fiber_leaf=int(sweep[2])
            a.fiber_shadow='auto' if sweep[1]=='base' else sweep[1]+'-queue'
        cmd,env=command(a,film,True)
        if getattr(a,'fiber_blas',None)=='guided':
            assert env['RT_FIBER_FOREST']=='guided', 'Run pilot first'
        # Keep the reference fixed even after enabling tuned dispatch in Auto.
        for key in ('RT_WFL_DIAGNOSTIC','RT_WFL_LAST','RT_STUDIO_STAGES','RT_STUDIO_TIGHT',
                    'RT_STUDIO_FIBER','RT_STUDIO_LINKS'):
            env.pop(key,None)
        if mode!='auto' and not hasattr(a,'fiber_shadow'):env.pop('RT_STUDIO_LOCAL',None)
        if wrap:env['RT_STUDIO_WRAP_ONCE']='1'
        if flat:env['RT_STUDIO_FLAT_MATERIAL']='1'
        if mode in ('wrap-link','queue-link'):env['RT_STUDIO_LINKS']='1'
        if mode in ('wrap-depth','queue-depth'):env['RT_STUDIO_BOUNCE']='1'
        env['RT_STUDIO_TIMING']='1'
        if stages:env.update(RT_STUDIO_STAGES='1',RT_WFL_LAST='1',RT_STUDIO_FRAMES='6')
        else:
            frames=int(os.environ.get('BENCH_FRAMES','6'))
            if not 6<=frames<=64: raise ValueError('Expected 6 to 64 resident frames')
            env['RT_STUDIO_FRAMES']=str(frames)
        if mode in ('hair','root'):
            if not stages:raise ValueError('Diagnostics only allowed with stages')
            env['RT_WFL_DIAGNOSTIC']=mode
        elif mode=='tight':env['RT_STUDIO_TIGHT']='1'
        elif mode in ('links','fiber','both'):
            if mode!='links':env['RT_STUDIO_FIBER']='1'
            if mode!='fiber':env['RT_STUDIO_LINKS']='1'
        elif mode not in ('base','auto') and not hasattr(a,'fiber_shadow'):env['RT_STUDIO_LOCAL']=mode
        path=prefix.with_suffix('.log')
        film.unlink(missing_ok=True)
        loads=[]
        with path.open('wb') as log:
            with subprocess.Popen(cmd,env=env,stdout=log,stderr=subprocess.STDOUT) as proc:
                peak=None if stages else wait_peak(proc,loads)
        text=path.read_text(errors='replace')
        if proc.returncode:raise RuntimeError(text[-650:])
        assert 'studio_sources=17 ' in text
        if framed:
            count=int(re.search(r'fiber_blas=(\d+)',text)[1])
            rotated=int(re.search(r'fiber_rotations=(\d+)',text)[1])
            assert count>0 and rotated==(0 if frame_mode=='directions' else count)
        if getattr(a,'fiber_blas',None)=='adaptive':
            assert 'fiber_layout_histogram=' in text
        if interval:
            assert int(re.search(r'fiber_rotations=(\d+)',text)[1])==int(re.search(r'fiber_blas=(\d+)',text)[1])>0
        if queue:
            assert env['RT_FIBER_FOREST']==a.fiber_blas
            assert 'fiber_blas=' in text
            assert 'studio_local='+env.get('RT_STUDIO_LOCAL','128')+'\n' in text
            if mode=='profile-queue' and stages:
                split=list(map(float,re.search(r'studio_queue_bounce_ms=([0-9.,eE+-]+)',text)[1].split(',')))
                assert len(split)==20 and min(split)>=0
                prefix.with_suffix('.split').write_text(json.dumps(split))
        elif mode=='pilot' or interval or framed or mode.startswith(('forest','compare-','leaf','obb','density')):
            assert 'fiber_blas=' in text
            assert 'studio_local='+env['RT_STUDIO_LOCAL']+'\n' in text
        elif mode in ('selected','calibrated'):assert 'studio_local='+('stable' if api=='dxr' else '128')+'\n' in text
        elif hasattr(a,'fiber_shadow') or mode in ('32','128','inline','lean','tail'):assert f'studio_local={mode}\n' in text
        if mode=='auto':assert ('studio_local='+env['RT_STUDIO_LOCAL']+'\n') in text
        if mode=='fiber':assert 'studio_variants=1,0,0' in text
        if mode=='links':assert 'studio_variants=0,1,0' in text
        rgb=read_pfm(film)
        assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all()
        if mode.startswith('density'):
            assert 'fiber_density_range=' in text
        if mode=='pilot':
            import studio_fiber
            base=int(re.search(r'fiber_instance_base=(\d+)',text)[1])
            counts=list(map(int,re.search(r'fiber_leaf_counts=([0-9,]+)',text)[1].strip(',').split(',')))
            assert base+sum(counts)<=1024 and sum(counts)==int(re.search(r'fiber_blas=(\d+)',text)[1])
            flat=rgb.reshape(-1,3)
            assert not flat[:base].any() and not flat[base+sum(counts):].any()
            assert flat.max()<2**24 and flat.min()>=0
            leaves=[]
            for n in counts:
                leaves.append(flat[base:base+n].astype(int).tolist())
                base+=n
            plan=studio_fiber.traffic_plan(leaves)
            payload=json.dumps(dict(leaves=leaves,plan=plan,peak=peak,
                times=re.search(r'studio_frames_ms=([0-9.,eE+-]+)',text)[1]))
            prefix.with_suffix('.visits').write_text(payload)
            dest=studio_fiber.profile(a).with_suffix('.visits')
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_text(payload)
            print(api,plan,flat.sum(axis=0,dtype=np.float64),flush=True)
            continue
        if interval and mode.endswith('-count'):
            candidates,rays,omitted=map(int,rgb.sum(axis=(0,1),dtype=np.float64))
            assert candidates>0 and rays>0 and omitted>=0
            stats=dict(api=api,mode=mode,candidates=candidates,rays=rays,omitted=omitted)
            prefix.with_suffix('.counts').write_text(json.dumps(stats))
            print(stats,flush=True)
            continue
        if (framed and mode.endswith('-count')) or mode in ('obb-count','density-obb-count','obb-lite-count'):
            tested,skipped,hits=map(int,rgb.sum(axis=(0,1),dtype=np.float64))
            assert tested>0 and 0<=skipped<=tested and 0<=hits<=tested-skipped
            stats=dict(api=api,mode=mode,tested=tested,skipped=skipped,hits=hits)
            prefix.with_suffix('.counts').write_text(json.dumps(stats))
            print(stats,flush=True)
            continue
        if mode.startswith('compare-'):
            code=rgb[:,:,0].astype(np.int32)
            assert np.array_equal(code,rgb[:,:,0]) and code.min()>=0 and code.max()<=6*12*256  # cumulative sample index over six resident frames
            valid=code>0
            counts=np.bincount((code[valid]-1)%4,minlength=4)
            result=dict(api=api,mode=mode,closest=int(counts[0]),count=int(counts[1]),
                        id_sum=int(counts[2]),opaque=int(counts[3]))
            for stage in range(4):
                mask=valid & ((code-1)%4==stage)
                if not mask.any():continue
                v=int(code[mask].min())-1
                y,x=np.argwhere(code==v+1)[0]
                result[str(stage)]=[v//256,v%256//4,int(x),int(y),*map(int,rgb[y,x,1:])]
            prefix.with_suffix('.hits').write_text(json.dumps(result))
            print(result,flush=True)
            continue
        if mode in ('bundle-count','cell-count'):
            queries,probes,hits=map(int,rgb.sum(axis=(0,1),dtype=np.float64))
            assert 0<=hits<=queries<=probes<=2*queries and queries>0
            if mode=='cell-count':assert probes==queries
            counters=dict(api=api,mode=mode,queries=queries,probes=probes,hits=hits)
            prefix.with_suffix('.counts').write_text(json.dumps(counters))
            print(counters,flush=True)
            continue
        if not i:ref=rgb.copy()
        diff=rgb.astype(float)-ref
        def numbers(key):return list(map(float,re.search(key+r'=([0-9.,eE+-]+)',text)[1].split(',')))
        gpu=numbers('studio_stage_bounce_ms' if stages else 'studio_frames_ms')
        assert len(gpu)==(12 if stages else frames)
        ms=sum(gpu) if stages else statistics.median(gpu[1:])
        row=dict(loads=loads,blas=int(re.search(r"fiber_blas=(\d+)",text)[1]) if "fiber_blas=" in text else 0,api=api,mode=mode,index=i,gpu=gpu,ms=ms,peak=peak,max_abs=float(abs(diff).max()),rmse=float(np.sqrt(np.mean(diff**2))))
        records.append(row)
        prefix.with_suffix('.json').write_text(json.dumps(row))
        print(api,i,mode,round(ms,2),peak,row['max_abs'],flush=True)

    if calibrate:
        import studio_fiber
        a.fiber_plan=studio_fiber.read_plan(a)
        print('calibration', api, studio_fiber.save(a,records),flush=True)
