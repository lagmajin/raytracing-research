"""Optional OIDN emission-preservation integration with the official runtime."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm


def run(cmd,ok=True):
    process=subprocess.run([str(x) for x in cmd],capture_output=True,text=True)
    if (process.returncode==0)!=ok: raise AssertionError((cmd,process.stdout,process.stderr))
    return process


def pfm(path,values):
    h,w=values.shape[:2]
    path.write_bytes(f'PF\n{w} {h}\n-1.0\n'.encode()+np.ascontiguousarray(values[::-1],dtype='<f4').tobytes())


renderer,probe,runtime=(Path(v).resolve() for v in sys.argv[1:4])
with tempfile.TemporaryDirectory() as folder:
    root=Path(folder); beauty=root/'beauty.pfm'; emission=root/'emission.raw'
    run([renderer,ROOT/'scenes/cornell.rt',beauty,4,123,4,'--emission-aov',emission])
    source=read_pfm(beauty); h,w=source.shape[:2]
    emit=np.fromfile(emission,dtype='<f4').reshape(h,w,3)
    assert np.max(emit)>1
    emission_pfm=root/'emission.pfm'; pfm(emission_pfm,emit)
    def process(name,flag,path,ok=True):
        target=root/(name+'.pfm')
        p=run([sys.executable,ROOT/'tools/denoise_oidn.py',beauty,target,'--probe',probe,
               '--oidn-bin',runtime,'--threads',2,flag,path],ok)
        if not ok: assert not target.exists()
        return target,p
    raw,p=process('raw','--emission-raw',emission)
    assert json.loads(p.stdout)['emission_preserved']
    mapped,_=process('pfm','--emission-pfm',emission_pfm)
    np.testing.assert_array_equal(read_pfm(raw),read_pfm(mapped))
    # OIDN can spread residual light onto an emitter, so compare the actual
    # residual-only filter plus the preserved emission, not emitter pixels
    # against the original beauty.
    residual=root/'residual.pfm'; pfm(residual,np.maximum(source-emit,0))
    reference=root/'filtered-residual.pfm'
    run([sys.executable,ROOT/'tools/denoise_oidn.py',residual,reference,'--probe',probe,
         '--oidn-bin',runtime,'--threads',2])
    np.testing.assert_allclose(read_pfm(raw),read_pfm(reference)+emit,atol=2e-6,rtol=2e-6)
    wrong=root/'wrong.raw'; np.full((h,w,3),100,dtype='<f4').tofile(wrong)
    process('wrong','--emission-raw',wrong,False)
    short=root/'short.raw'; short.write_bytes(b'\x00')
    process('short','--emission-raw',short,False)
    print('OIDN emission-preservation checks passed')
