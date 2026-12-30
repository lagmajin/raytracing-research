"""#109 constrained, global MARS splitting. Freeze a shader before evaluation."""
import argparse
import json
from pathlib import Path
import time
import numpy as np
from mis_live130 import compile_one, session, measure


def kitchen_flags(api):
    # Only valid for the triangle-only Kitchen transport experiment with
    # shadow history disabled. Leave general-purpose shaders untouched.
    return ['-DRT_NO_WITNESS99', '-DRT_OPAQUE_ONCE99' if api=='dxr' else '-DRT_ENDPOINT99']


def choose(rows):
    # Fit the primary NEE term only. Continuation count stays fixed.
    n = np.array([1., 2., 4.])
    v = np.array([r['variance'] for r in rows['71']])
    cost = np.mean([[r['gpu_ms'][0] for r in rows[k]] for k in ['19','71']],axis=0)
    b,a = np.polyfit(1/n, v[1:], 1)
    d,c = np.polyfit(n, cost[1:], 1)
    beta = 1.
    valid = min(a,b,c,d)>0 and np.isfinite([a,b,c,d]).all()
    if valid:
        for _ in range(32):
            # Eq. 2 splitting branch with V=a+b/beta, C=c+d*beta.
            beta = float(np.clip(np.sqrt((c+d*beta)*b/(d*(a+b/beta))),1,4))
        # In this model inverse efficiency differs from its minimum by
        # a*d*n + b*c/n - 2*sqrt(a*d*b*c). Round on the log scale.
        best = 1+int(np.argmin(abs(np.log(n/beta))))
    else:
        # Divergent execution can make a smaller count more expensive.
        # Use the measured frontier only when both pilots win independently.
        best = int(np.argmin(np.where(v<=v[0],v*cost,np.inf)))
        if any(rows[k][best]['gpu_ms'][0]>=rows[k][0]['gpu_ms'][0] for k in ['19','71']):
            best=0
    # Require improvement on the raw pilot as well as the proxy.
    if v[best]>v[0] or v[best]*cost[best] >= .99*v[0]*cost[0]:
        best = 0
    return dict(slot=best,model="split" if valid else "measured",beta=beta,fit=[a,b,c,d],cost=cost.tolist(),variance=v.tolist())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('api',choices=['dxr','vulkan'])
    p.add_argument('--seed',type=int,default=233)
    p.add_argument('--original-kernel', action='store_true')
    args=p.parse_args()
    api=args.api
    args.room=Path('out/interiors/kitchen')
    args.triangles=True
    start=time.perf_counter()
    decision=choose(json.loads((args.out/f'{api}.json').read_text()))
    print(api,decision,flush=True)
    slot=decision['slot']
    flags=['-DRT_TRIANGLE_QUERY=1',f'-DRT_TICKET119={args.seed}']
    if api=='vulkan':
        flags.extend([f'-DRT_AREA_TEST_SEED={args.seed}',f'-DRT_WALK_TEST_SEED={args.seed}'])
    if not args.original_kernel:
        flags.extend(kitchen_flags(api))
    decision['optimized_kernel']=not args.original_kernel
    if slot:
        flags.extend(['-DRT_MIS_BALANCE_256=256',f'-DRT_MARS109={2**(slot-1)}'])
    path=args.out/f'{api}-chosen.bin'
    compile_one(api,path,flags)
    with session(api,args,[path],f'chosen-{args.seed}') as frame:
        image=frame(0,True)
        if not np.isfinite(image).all():
            raise RuntimeError('nonfinite image')
        decision['startup_s']=time.perf_counter()-start
        for _ in range(5):
            frame(0)
        decision['gpu_ms']=np.percentile(measure(frame,[0],8,8)[0],[50,95,99]).tolist()
    (args.out/f'{api}-decision.json').write_text(json.dumps(decision,indent=2))
