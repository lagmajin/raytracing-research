"""Exercise Light Mix composition and keyframe interpolation on known layers."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm


def pfm(path,value):
    with path.open('wb') as f:
        f.write(b'PF\n1 1\n-1.0\n')
        f.write(np.asarray(value,dtype='<f4').tobytes())


def call(folder,output,*args,ok=True):
    p=subprocess.run([sys.executable,str(ROOT/'tools/light_mix_compose.py'),str(folder),str(output),*args],capture_output=True,text=True)
    if (p.returncode==0)!=ok: raise AssertionError(p.stderr)
    return p


def main():
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp); layers=d/'layers'; layers.mkdir()
        pfm(layers/'rest.pfm',[.25,.5,.75]); pfm(layers/'a.pfm',[1,2,3]); pfm(layers/'b.pfm',[.5,.25,.125])
        manifest={'format':'rt-light-mix-v1','width':1,'height':1,'remainder':'rest.pfm',
                  'lights':[{'index':0,'object':'lamp','file':'a.pfm','rgb':[2,1,0]},
                            {'index':1,'object':'lamp','file':'b.pfm','rgb':[2,1,0]}]}
        (layers/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
        default=d/'default.pfm'; call(layers,default)
        np.testing.assert_allclose(read_pfm(default)[0,0],[3.25,2.75,.75],rtol=1e-6,atol=1e-6)
        call(layers,default,ok=False)  # never overwrite an existing output
        config=d/'mix.json'
        config.write_text(json.dumps({'keyframes':[{'time':0,'objects':{'lamp':[0,0,0]}},
                                                    {'time':2,'objects':{'lamp':[2,4,6]}}]}),encoding='utf-8')
        output=d/'frame.pfm'; call(layers,output,'--config',str(config),'--time','1')
        np.testing.assert_allclose(read_pfm(output)[0,0],[1.75,5,10.125],rtol=1e-6,atol=1e-6)
        prefix=d/'animation'; call(layers,prefix,'--config',str(config),'--frames','3','--fps','1')
        np.testing.assert_allclose(read_pfm(d/'animation_0001.pfm'),read_pfm(output),rtol=0,atol=0)
        config.write_text('{"objects":{"missing":[1,1,1]}}',encoding='utf-8')
        call(layers,d/'invalid.pfm','--config',str(config),ok=False)
        assert not (d/'invalid.pfm').exists()


if __name__=='__main__': main()
