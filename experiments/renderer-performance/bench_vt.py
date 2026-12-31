"""Compare resident Vulkan texture paging and a separate light-count control."""
from bench_aux_frames import Path, root, command, SimpleNamespace, subprocess, sys, time, json, read_pfm, np
import re, statistics, tempfile

for name in sys.argv[1:]:
    if name.startswith('--'):continue
    scene=Path(name).resolve(strict=True)
    lights='--lights' in sys.argv[1:]
    film=root/'vt.pfm'
    cache=root/f'{scene.stem}.vt'
    gather="--gather" in sys.argv
    release="--release" in sys.argv
    if not gather and not release:cache.unlink(missing_ok=True)
    modes=['base','lit','lit','base'] if lights else ['base','cold','warm','warm','base']
    if gather:modes=["base","warm","gather","gather","warm","base"]
    if release:modes=['base','warm','warm','base']
    if release and "--repeat" in sys.argv:modes=['base','warm']*2+['warm','base']*2
    for i,mode in enumerate(modes):
        path=root/f'{scene.stem}-vt-{mode}-{i}-{2 if release else int(gather)}.log'
        src=scene
        if mode=='lit':
            with tempfile.NamedTemporaryFile(dir=scene.parent,suffix='.rt',delete=False) as f:
                src=Path(f.name)
                f.write(scene.read_bytes()+b'\nquad testLight 0 -1 4 1 0 0 0 -1 0\n')
        a=SimpleNamespace(scene=src,build=None,backend='vulkan',guides=None,spp=2,seed=42,depth=3,gpu_memory='virtual' if release and mode=='warm' else 'ray-hot')
        cmd,env=command(a,film,False)
        env.update(RT_GRID_WAVE=str(root/('gather' if mode=='gather' else 'native')),RT_AUX_REPEAT='1',RT_STUDIO_TIMING='1')
        if release:
            env['RT_GRID_WAVE']=str(Path('build-hybrid-preview-vulkan/nri-shaders/nri_hybrid_direct_shadow.comp.spv').resolve())
        if mode in ('cold','warm','gather'):env['RT_VT_FILE']=str(cache)
        film.unlink(missing_ok=True)
        try:
            with path.open('wb') as log:
                start=time.perf_counter()
                subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
                wall=time.perf_counter()-start
        finally:
            if src!=scene:src.unlink()
        rgb=read_pfm(film)
        assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all() and np.any(rgb)
        if i==0:ref=rgb.copy()
        text=path.read_text(errors='replace')
        frames=list(map(float,re.search(r'studio_frames_ms=([0-9.,eE+-]+)',text)[1].split(',')))
        assert len(frames)==6 and min(frames)>0
        local=int(re.findall(r'studio_budget=complete local=(\d+)',text)[-1])
        vt=re.findall(r'vt_(?:pages|bypass)=[0-9/]+',text)
        if mode in ('cold','warm','gather'):assert vt
        print(json.dumps(dict(scene=scene.stem,mode=mode,index=i,frames=frames,
              median=statistics.median(frames[1:]),wall=wall,local=local,vt=vt,
              lights=int(re.search(r' lights=(\d+)',text)[1]),max_error=float(abs(rgb-ref).max()))),flush=True)
