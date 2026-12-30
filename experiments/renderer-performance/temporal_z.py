"""GPU timestamp trials and static Kitchen temporal error. Run from repo root."""
from pathlib import Path
import json
import subprocess
import numpy as np
from live_temporal import command, update
from dxr_resident import read_pfm

root=Path('out/temporal-z')
root.mkdir(exist_ok=True)
image=root/'view.pfm'


def trial(mode,count,reference=None,seed=None):
    shader=root/f'{mode}.spv'
    flags=[] if mode==0 else [f'-DRT_Z_TIME={mode}']
    if mode==4:
        flags=['-DRT_NILE_GRID=1','-DRT_NILE_PATH=1']
    if mode==3:
        flags=['-DRT_NILE_GRID=1']
    if seed is not None:
        flags += [f'-DRT_AREA_TEST_SEED={seed}',f'-DRT_WALK_TEST_SEED={seed}']
    if count==1:
        # Keep area sampling enabled and set the forward and MIS reverse
        # budgets to one instead of switching to the light centroid.
        flags+=['-DRT_Z_ONE=1']
    subprocess.run(['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',
                    '-DRT_TRIANGLE_QUERY=1',*flags,'shaders/nri_hybrid_direct_shadow.comp',
                    '-o',shader],check=True)
    args=command('vulkan',Path('build-hybrid-preview-vulkan'),Path('out/interiors/kitchen'),image,'--interactive')
    args[7]=shader
    for option in ('--area-samples','--indirect-samples'):
        args[args.index(option)+1]=str(max(count,2) if option=='--area-samples' else count)
    args+=['--triangle-queries','--direct-mode','full-ray','--mis','--ray-only','--sequence-frames']
    with (root/'latest.log').open('w') as log, subprocess.Popen(args,stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=log,text=True) as proc:
        try:
            update(proc)
            # Hold out frames 48..111 at four samples for the reference.
            if reference is None:
                for _ in range(48):
                    update(proc,'trace 0 0 0')
            total=np.zeros((1080,1920,3),dtype=np.float64)
            errors={}
            robust={}
            for frame in range(1,65 if reference is None else 17):
                update(proc,'view 0 0 0')
                pixels=read_pfm(image)
                if frame==1:
                    first=pixels.copy()
                if frame==2:
                    assert np.any(first!=pixels)
                total+=pixels
                if reference is not None and frame in (1,2,4,8,16):
                    delta=total/frame-reference
                    block=delta.reshape(270,4,480,4,3).mean(axis=(1,3))
                    errors[frame]=[float(np.mean(v*v)) for v in (delta,block)]
                    if seed is not None and frame in (8,16):
                        energy=np.mean(delta*delta,axis=2).ravel()
                        keep=int(.999*energy.size)
                        robust[frame]=dict(trimmed=float(np.partition(energy,keep)[:keep].mean()),
                                           mae=float(np.abs(delta).mean()),bias=float(delta.mean()),
                                           log_mse=float(np.mean((np.log1p(np.maximum(total/frame,0))-
                                                                  np.log1p(np.maximum(reference,0)))**2)))
            assert np.isfinite(total).all() and total.max()>0
            if reference is None:
                return total/64
            timings=[update(proc,'trace 0 0 0')[0] for _ in range(26)][2:]
            return dict(mode=mode,count=count,errors=errors,gpu=timings,seed=seed,robust=robust,
                        median=float(np.median(timings)),p95=float(np.percentile(timings,95)))
        finally:
            proc.stdin.close()
            proc.wait(timeout=30)


if __name__=='__main__':
    import sys
    if '--confirm' in sys.argv:
        # Reuse the reference saved by --nile-path. Vary both random shifts
        # without changing the held-out reference or the scene.
        ref=np.load(root/'reference.npy')
        rows=[]
        for count in (1,2):
            for mode in (4,0):
                row=trial(mode,count,ref,87173)
                rows.append(row)
                print(count,mode,row['errors'][16],row['robust'][16],flush=True)
                (root/'confirm.json').write_text(json.dumps(rows,indent=2)+'\n')
        sys.exit(0)
    path='--nile-path' in sys.argv
    nile='--nile' in sys.argv
    ref=trial(0,4)
    np.save(root/"reference.npy",ref)
    rows=[]
    for count in (1,2,4):
        for mode in ((0,3,4) if path else (0,3) if nile else (0,1,2)):
            row=trial(mode,count,ref)
            rows.append(row)
            print(count,mode,row['median'],row['errors'][16],flush=True)
            (root/('nile-path.json' if path else 'nile.json' if nile else 'results.json')).write_text(json.dumps(rows,indent=2)+'\n')
