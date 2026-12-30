"""Full HD Kitchen material and compiler comparison, independent render sessions."""
import argparse,json,time
from pathlib import Path
import numpy as np
from mis_live130 import compile_one,session,read_pfm,measure
from mars109 import kitchen_flags
from moving_policy130 import display

p=argparse.ArgumentParser()
p.add_argument('api',choices=['dxr','vulkan'])
p.add_argument('--slang',type=Path)
p.add_argument('--legacy',type=Path,help='Directory containing previous shaders/ and include/')
args=p.parse_args()
api=args.api
args.room=Path('out/interiors/kitchen')
args.out=Path('out/interop')
args.out.mkdir(parents=True,exist_ok=True)
args.seed=42
args.triangles=True
files=[args.out/f'{api}-native.bin']
flags=['-DRT_TRIANGLE_QUERY=1','-DRT_MIS_BALANCE_256=256','-DRT_MARS109='+('2' if api=='dxr' else '4')]+kitchen_flags(api)
if api=='vulkan':
    flags+=['-DRT_AREA_TEST_SEED=42','-DRT_WALK_TEST_SEED=42']
compile_one(api,files[0],flags)
if args.slang:
    if api!='dxr':
        p.error('only the DXR renderer loads the Slang path kernel')
    files.append(args.slang)
if args.legacy:
    from contextlib import chdir
    files.insert(0,args.out/f'{api}-legacy.bin')
    target=files[0].resolve()
    with chdir(args.legacy):
        compile_one(api,target,flags)
ref_path=Path(f'out/variance124/{api}-307.pfm')
ref=read_pfm(ref_path) if ref_path.exists() else None
rows=[]
for idx,label in enumerate(['kitchen','kitchen-openpbr','kitchen-openpbr','kitchen']):
    args.scene_file=args.room/(label+'.rt')
    start=time.perf_counter()
    active=files[1:] if args.legacy and label!='kitchen' else files
    with session(api,args,active.copy(),str(idx)) as frame:
        setup=time.perf_counter()-start
        images=[frame(i,True) for i in range(len(active))]
        if idx==0:
            baseline=images[0]
        for i in range(len(active)):
            for _ in range(5):
                frame(i)
        times=measure(frame,list(range(len(active))),8,8)
        for i,image in enumerate(images):
            assert np.isfinite(image).all() and image.max()>0
            delta=image-baseline
            row=dict(scene=label,slot=i,shader=active[i].name,setup_s=setup,gpu_ms=np.percentile(times[i],[50,95,99]).tolist(),
                mse=float(np.mean((image-ref)**2)) if ref is not None else None,changed=int(np.any(delta!=0,axis=2).sum()),
                compiler_delta=float(abs(image-images[0]).max()),rmse=float(np.sqrt(np.mean(delta**2))))
            rows.append(row)
            print(row,flush=True)
            display(image,args.out/f'{api}-{label}-{i}.png')
            (args.out/f'{api}-times.json').write_text(json.dumps(rows,indent=2))
