"""Measure memory variants with the standard Ray Studio path and static resident batches."""
from bench_aux_frames import Path, root, command, SimpleNamespace, subprocess, sys, time, json, read_pfm, np
import re, statistics, os

api=sys.argv[1]
assert api in ('dxr','vulkan')
for name in sys.argv[2:]:
    scene=Path(name).resolve(strict=True)
    film=root/f'memory-{api}.pfm'
    modes=['original','local','pool','pack','release','all']
    lean=os.getenv("BENCH_LEAN")=="1"
    if lean:modes=["original","lean"]
    tag="lean" if lean else "memory"
    if os.getenv('BENCH_HOT')=='1':
        assert api=='vulkan' and not lean
        modes=['all','hot','metadata']
        tag='hot'
        if os.getenv('HOT_REPEAT')=='1':
            modes=['all','hot','all','hot']
            tag='paired'
        if os.getenv('HOT_RAY')=='1':
            modes=['all','ray-hot']
            tag='ray'
    for index,mode in enumerate(modes+modes[::-1]):
        a=SimpleNamespace(scene=scene,build=None,backend=api,guides=None,spp=2,seed=42,depth=3,gpu_memory=mode)
        cmd,env=command(a,film,False)
        env.update(RT_GRID_WAVE=str(root/'native'),RT_AUX_REPEAT='1',RT_STUDIO_TIMING='1')
        film.unlink(missing_ok=True)
        path=root/f'{scene.stem}-{api}-{tag}-{index}.log'
        with path.open('wb') as log:
            start=time.perf_counter()
            subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
            wall=time.perf_counter()-start
        rgb=read_pfm(film)
        assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all() and np.any(rgb)
        if index==0:ref=rgb.copy()
        text=path.read_text(errors='replace')
        series=re.search(r'studio_frames_ms=([0-9.,eE+-]+)',text)
        frames=list(map(float,series[1].split(',')))
        assert len(frames)==6 and min(frames)>0
        local=int(re.findall(r'studio_budget=complete local=(\d+)',text)[-1])
        if mode in ('hot','metadata'):assert 'hot_stream=' in text and f'cold_textures={int(mode=="metadata")}' in text
        markers=' '.join(re.findall(r'(?:hot_stream|cold_textures|scene_pool|blas_pack|stage_release)=[0-9/]+',text))
        print(json.dumps(dict(scene=scene.stem,api=api,mode=mode,index=index,frames=frames,
              median=statistics.median(frames[1:]),wall=wall,local=local,markers=markers,
              max_error=float(abs(rgb-ref).max()))),flush=True)
