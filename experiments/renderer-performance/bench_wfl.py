"""Matched WFL frame batches. Run from repository root, passing a scene and output directory."""
from bench_aux_frames import Path, command, SimpleNamespace, subprocess, sys, time, json, read_pfm, np
import re, statistics

scene=Path(sys.argv[1]).resolve(strict=True)
root=Path(sys.argv[2]).resolve()
root.mkdir(exist_ok=True,parents=True)
data=scene.with_suffix('.wfl').read_text().split()
count=int(data[0])
assert len(data)==3+16*count and count>0
assert all(max(map(float,data[i+12:i+15]))>0 for i in range(3,len(data),16))
for api in sys.argv[3:] or ('dxr','vulkan'):
    variants=['original','pool','pack','release','all']
    cache=root/'pages.mask'
    if api=='vulkan':
        variants+=['ray-hot','virtual']
        cache.unlink(missing_ok=True)
    for i,mode in enumerate(variants+variants[::-1]+['auto']):
        prefix=root/f'{api}-{i}-{mode}'
        film=prefix.with_suffix('.pfm')
        a=SimpleNamespace(scene=scene,build=None,backend=api,guides=None,spp=12,seed=42,depth=4,
            gpu_memory=mode,scene_memory='auto')
        cmd,env=command(a,film,True)
        env.update(RT_STUDIO_FRAMES='6',RT_STUDIO_TIMING='1')
        if mode=='virtual':env['RT_VT_FILE']=str(cache)
        film.unlink(missing_ok=True)
        path=prefix.with_suffix('.log')
        with path.open('wb') as log:
            start=time.perf_counter()
            rc=subprocess.call(cmd,env=env,stdout=log,stderr=subprocess.STDOUT)
            wall=time.perf_counter()-start
        text=path.read_text(errors='replace')
        if rc:raise RuntimeError(text[-700:])
        assert f'studio_sources={count} ' in text
        rgb=read_pfm(film)
        assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all() and np.any(rgb)
        if i==0:ref=rgb.copy()
        frames=list(map(float,re.search(r'studio_frames_ms=([0-9.,eE+-]+)',text)[1].split(',')))
        assert len(frames)==6 and min(frames)>0
        local=int(re.findall(r'studio_budget=complete local=(\d+)',text)[-1])
        diff=rgb.astype(float)-ref
        markers=' '.join(re.findall(r'(?:scene_pool|blas_pack|stage_release|vt_pages|vt_bypass)=[0-9/]+',text))
        if mode=='virtual':assert 'vt_pages=' in markers or 'vt_bypass=' in markers
        if mode=='auto':
            assert 'blas_pack=' in markers
            if api=='vulkan':assert 'ray_only=1' in text
        row=dict(api=api,mode=mode,index=i,sources=count,frames=frames,median=statistics.median(frames[1:]),
                 wall=wall,local=local,markers=markers,peak=float(abs(diff).max()),rmse=float(np.sqrt(np.mean(diff**2))))
        with prefix.with_suffix('.json').open('w') as out:json.dump(row,out)
        print(api,i,mode,row['median'],local,markers,row['peak'],flush=True)
