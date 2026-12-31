"""Native Vulkan VT regression. Exercise cache hits, stale misses and a truncated mask."""
from bench_aux_frames import Path, root, command, SimpleNamespace, subprocess, read_pfm, np
import re
from tempfile import TemporaryDirectory

with TemporaryDirectory(dir=root) as tmp:
    folder=Path(tmp)
    scene=folder/'test.rt'
    source=Path('scenes/softbox_blocks.rt').read_text().replace('size 960 570','size 320 180')
    scene.write_text(source.replace('material clay','albedo-map plaster floor.pfm\nmaterial clay'))
    pixels=np.random.default_rng(42).random((512,512,3),dtype=np.float32)
    (folder/'floor.pfm').write_bytes(b'PF\n512 512\n-1.0\n'+pixels.tobytes())
    settings=SimpleNamespace(scene=scene,build=None,backend='vulkan',guides=None,spp=2,seed=42,depth=3)
    mask=folder/'mask'
    for case in ('control','cold','warm','partial','truncated'):
        settings.gpu_memory='ray-hot' if case=='control' else 'virtual'
        film=folder/(case+'.pfm')
        cmd,env=command(settings,film,False)
        if case!='control':env['RT_VT_FILE']=str(mask)
        if case=='partial':
            pages=bytearray(mask.read_bytes())
            pages[pages.index(1)]=0
            mask.write_bytes(pages)
        if case=='truncated':mask.write_bytes(b'x')
        result=subprocess.run(cmd,env=env,capture_output=True,text=True)
        if result.returncode:raise RuntimeError(result.stderr[-500:])
        rgb=read_pfm(film)
        if case=='control':
            assert np.isfinite(rgb).all() and np.any(rgb)
            ref=rgb
            continue
        assert np.array_equal(rgb,ref)
        match=re.search(r'vt_pages=(\d+)/(\d+)/(\d+)',result.stderr)
        assert match,result.stderr[-500:]
        old,total,new=map(int,match.groups())
        if case in ('cold','truncated'):assert old==0 and 0<new<total
        if case=='warm':assert old>0 and new==0
        if case=='partial':assert new==1
        print(case,old,total,new)
