"""Offline Neyman allocation for the Vulkan resident runner.
Calibrate once per scene, validate on disjoint production seeds. The first-order
variance model ignores MIS coupling. Do not accept the prediction without A/B.
"""
from pathlib import Path
import itertools
import subprocess
import json
import numpy as np
from transport_sweep import measure,read_pfm,out


def pilot(room,area,walk,flags):
    subprocess.run(['glslangValidator','-V','--target-env','vulkan1.2',
                    *[f'-DRT_{x}_TEST_SEED=391' for x in flags],
                    'shaders/nri_hybrid_direct_shadow.comp','-o',str(out/'pilot.spv')],check=True)
    data,f=measure('vulkan',room,walk,'base',area=area,pilot=True)
    return data['static_ms'][0],read_pfm(f,dtype=np.float32)


def calibrate(room):
    # Alternate seeds without changing the other estimator. This is a
    # sensitivity estimate, not an independent reference of the true integral.
    t0,ref=pilot(room,4,4,['AREA','WALK'])
    ta,a=pilot(room,4,4,['WALK'])
    tb,b=pilot(room,4,4,['AREA'])
    va,vb=[float(np.mean((im-ref)**2,dtype=np.float64))*2 for im in [a,b]]
    base=float(np.median([t0,ta,tb]))
    ca=(pilot(room,16,4,['AREA','WALK'])[0]-base)/12
    cb=(pilot(room,4,16,['AREA','WALK'])[0]-base)/12
    candidates=[(4,4)]
    if min(ca,cb)>0 and min(va,vb)>0:
        candidates+=[(i,j) for i,j in itertools.product(range(2,17),range(1,9))
                     if ca*(i-4)+cb*(j-4)<=0]
    i,j=min(candidates,key=lambda p: va/p[0]+vb/p[1])
    executable=Path('build-hybrid-preview-dxr/Release/rt_transport_budget.exe')
    if executable.is_file():
        output=subprocess.check_output([executable,*map(str,(va,vb,ca,cb))],text=True)
        if tuple(map(int,output.split()))!=(i,j):
            raise ValueError('C++ allocation mismatch')
    check=[measure('vulkan',room,w,'base',area=n)[0] for n,w in [(4,4),(i,j),(i,j),(4,4)]]
    print(json.dumps(dict(calibration=room,var=[va,vb],cost=[ca,cb],allocation=[i,j],
                          validation=[(x['static_ms'][0],x['mse']) for x in check])),flush=True)


if __name__=='__main__':
    for name in ['bathroom','kitchen']:
        calibrate(name)
