"""Count shadow witnesses separately from the timed production kernels."""
from bench_aux_frames import command, read_pfm, root, SimpleNamespace, Path, np, sys, subprocess, json

def audit(scene, api, variant):
    film=root/f'audit-{api}.pfm'
    a=SimpleNamespace(scene=scene,build=None,backend=api,guides=None,spp=2,seed=42,depth=3,shadow_aux='fixed')
    cmd,env=command(a,film,False)
    env['RT_GRID_WAVE']=str(root/variant)
    film.unlink(missing_ok=True)
    with (root/f'{scene.stem}-{api}-{variant}.log').open('wb') as log:
        subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    rgb=read_pfm(film)
    if rgb.shape!=(1080,1920,3) or not np.isfinite(rgb).all() or np.any(rgb<0) or np.any(rgb!=np.floor(rgb)):
        raise RuntimeError('Expected integer counters')
    rays,hits,wrong=map(int,rgb.sum(axis=(0,1),dtype=np.float64))
    if not wrong<=hits<=rays:raise RuntimeError('Invalid witness counts')
    print(json.dumps(dict(scene=scene.stem,api=api,variant=variant,rays=rays,hits=hits,wrong=wrong)),flush=True)

if __name__=='__main__':
    for api in ('dxr','vulkan'):
        for name in sys.argv[1:]:
            for variant in ('audit_first','audit_deeper'):
                audit(Path(name).resolve(strict=True),api,variant)
