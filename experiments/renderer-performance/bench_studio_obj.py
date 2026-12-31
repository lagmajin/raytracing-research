"""Compare Ray Studio loader policies via its shared command builder."""
from bench_aux_frames import Path, root, command, SimpleNamespace, subprocess, psutil, sys, time, json, read_pfm, np

import os,re
resident=os.getenv('OBJ_RESIDENT')=='1'
for name in sys.argv[1:]:
    scene=Path(name).resolve(strict=True)
    for api in ('cpu','dxr','vulkan'):
        if resident and api=='cpu':continue
        a=SimpleNamespace(scene=scene,build=None,backend=api,guides=None,spp=1 if api=='cpu' else 2,seed=42,depth=3)
        film=root/'obj-memory.pfm'
        for index,mode in enumerate(('original','auto','auto','original')):
            a.obj_memory=mode
            cmd,env=command(a,film,False)
            if resident:
                env.update(RT_GRID_WAVE=str(root/'native'),RT_AUX_REPEAT='1',RT_STUDIO_TIMING='1')
            if api=='cpu': cmd+=['--workers','12']
            film.unlink(missing_ok=True)
            path=root/f'{scene.stem}-{api}-obj-{index}-{int(resident)}.log'
            with path.open('wb') as log:
                start=time.perf_counter()
                proc=subprocess.Popen(cmd,env=env,stdout=log,stderr=subprocess.STDOUT)
                task=psutil.Process(proc.pid)
                peak=0
                while proc.poll() is None:
                    try:peak=max(peak,task.memory_info().peak_wset)
                    except psutil.NoSuchProcess:break
                    time.sleep(.025)
                if proc.wait():raise RuntimeError(log.name)
                wall=time.perf_counter()-start
            rgb=read_pfm(film)
            assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all() and np.any(rgb)
            if index==0:ref=rgb.copy()
            text=path.read_text(errors='replace')
            frames=[]
            if resident:
                series=re.search(r'studio_frames_ms=([0-9.,eE+-]+)',text)
                frames=list(map(float,series[1].split(',')))
                assert len(frames)==6 and min(frames)>0
            print(json.dumps(dict(scene=scene.stem,api=api,mode=mode,index=index,frames=frames,wall=wall,peak=peak,
                                  max_error=float(abs(rgb-ref).max()))),flush=True)
