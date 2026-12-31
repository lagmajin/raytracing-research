"""Paired auxiliary shadow-tree experiments. Run build_aux_frames.py first."""
from pathlib import Path
from types import SimpleNamespace
import json,os,re,subprocess,sys,time
import numpy as np
import psutil
sys.path.insert(0,'tools')
from render import command,read_pfm,ROOT

root=ROOT/'out/aux-frames'
modes=['native','fixed','reinsert','dobb','both']
if os.environ.get('AUX_BUILDERS')=='1':
    modes=['native','fixed','morton','ploc']

if os.environ.get('AUX_BUILDERS')=='2':
    modes=['native','fixed','inline','split','inline_split']

parallel=os.environ.get('AUX_BUILDERS')=='4'
adaptive=parallel or os.environ.get('AUX_BUILDERS')=='3'
if adaptive:
    modes=['native','fixed','mini','auto_split','success','adaptive']

def trial(scene,api,mode,index,film,resident=True):
    cpu=api=='cpu'
    a=SimpleNamespace(scene=scene,build=None,backend=api,guides=None,spp=1 if cpu else 2,seed=42,depth=3,shadow_aux=mode)
    cmd,env=command(a,film,False)
    if cpu:
        cmd+=['--workers','12']
        if parallel:env['RT_MAIN_TIMING']='1'
    else:
        env['RT_STUDIO_TIMING']='1'
        if adaptive and resident:
            env['RT_AUX_REPEAT']='1'
    film.unlink(missing_ok=True)
    start=time.perf_counter()
    path=root/f'{scene.stem}-{api}-{index}-{mode}.log'
    peak=0
    with path.open('wb') as log,path.with_suffix('.err').open('wb') as err:
        proc=subprocess.Popen(cmd,env=env,stdout=log,stderr=err)
        task=psutil.Process(proc.pid)
        while proc.poll() is None:
            try:
                peak=max(peak,task.memory_info().peak_wset)
            except psutil.NoSuchProcess:
                break
            time.sleep(.025)
        proc.wait()
    text=path.read_text(errors='replace')+'\n'+path.with_suffix('.err').read_text(errors='replace')
    if proc.returncode: raise RuntimeError(text[-600:])
    def field(key,default=0):
        hits=re.findall(r'\b'+key+r'=([0-9.eE+-]+)',text)
        return max(map(float,hits),default=default)
    ms=field(dict(cpu='render_ms',dxr='gpu_dispatch_ms',vulkan='workload_ms')[api])
    if not cpu and not field('local'): raise RuntimeError('GPU usage unavailable')
    if not ms:raise RuntimeError(text[-500:])
    if mode!='native' and 'layout_ms=' not in text and os.environ.get('AUX_BUILDERS')=='1':
        raise RuntimeError('Missing auxiliary layout timing')
    if os.environ.get('AUX_BUILDERS')=='2' and mode!='native':
        assert 'integrated=' in text and field('splits')==(8 if 'split' in mode else 0)
    samples=[]
    if adaptive:
        if mode not in ('native','parallel') and 'workers_aux=' not in text:
            raise RuntimeError('Missing builder instrumentation')
        if not cpu and resident:
            series=re.findall(r'studio_frames_ms=([0-9.,eE+-]+)',text)
            if not series: raise RuntimeError(text[-500:])
            samples=list(map(float,series[-1].split(',')))
            if len(samples)!=6 or min(samples)<=0:raise RuntimeError(samples)
            ms=float(np.median(samples[1:]))
    if parallel and cpu and (not field('binary_ms') or field('parallel_main')!=int(mode.startswith('parallel'))):
        raise RuntimeError(text[-450:])
    return dict(binary=field('binary_ms'),nodes=field('nodes_main'),scratch=field('scratch_sum'),frames=samples,workers=field('workers_aux'),segments=field('pilot_segments'),
                pilot_hits=field('pilot_hits'),integrated=field('integrated'),loop_span=field('loop_span_ms'),splits=field('splits'),layout=field('layout_ms'),rebins=field('shadow8_rebins'),ms=ms,wall=time.perf_counter()-start,host=peak,local=field('local'),
                moves=field('shadow8_moves'),rotated=field('rotated'),size=field('shadow8_bytes'),build=field('build_ms'))

def compare(scene,api):
    film=root/(api+'.pfm')
    if adaptive and api!='cpu':
        trial(scene,api,'native','single',film,False)
        single=read_pfm(film).copy()
    variants=modes
    if parallel:variants=['native','parallel','fixed','bits','prefetch','parallel_scan'] if api=='cpu' else ['native','fixed','deeper']
    for index in range(2):
        for mode in variants[::1 if index==0 else -1]:
            row=trial(scene,api,mode,index,film)
            rgb=read_pfm(film)
            assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all() and np.any(rgb)
            if not index and mode=='native': ref=rgb.copy()
            if adaptive and api!='cpu' and not index and mode=='native':
                if not np.array_equal(single,rgb):
                    raise RuntimeError(f'replay mismatch {abs(single-rgb).max()}')
            diff=rgb.astype(float)-ref
            print(json.dumps(dict(scene=scene.stem,api=api,mode=mode,index=index,peak=float(abs(diff).max()),
                                  rmse=float(np.mean(diff**2)**.5),**row)),flush=True)

if __name__=='__main__':
    for name in sys.argv[1:]:
        for api in os.environ.get('AUX_APIS','dxr vulkan cpu').split():
            try: compare(Path(name).resolve(strict=True),api)
            except Exception as e:
                print('ERROR',name,api,repr(e),flush=True)
                if adaptive: raise
