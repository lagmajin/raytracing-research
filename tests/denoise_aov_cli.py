"""The CPU denoise guides use the same primary samples as the beauty image."""
import argparse
from pathlib import Path
import subprocess
import struct
import sys
import tempfile

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm

SCENE='''size 16 12
camera 0 0 4 0 0 0 0 1 0 35
material matte diffuse .4 .6 .8
object foreground
sphere matte 0 0 0 .7
env .1 .2 .3
'''


def run(cmd,ok=True):
    result=subprocess.run([str(x) for x in cmd],capture_output=True,text=True)
    if (result.returncode==0)!=ok:
        raise AssertionError(f'{cmd}: {result.stdout}\n{result.stderr}')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('renderer',type=Path)
    parser.add_argument('--dxr',action='store_true')
    args=parser.parse_args(); exe=args.renderer.resolve()
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder); scene=root/'case.rt'; scene.write_text(SCENE,encoding='utf-8')
        prefix=root/'guides'; base=root/'base.pfm'; guided=root/'guided.pfm'
        backend_flags=['--no-stats','--static-no-stats'] if args.dxr else []
        cmd=[exe,scene,base,32,354,4,'--camera-iid',*backend_flags]
        run(cmd)
        run([exe,scene,guided,32,354,4,'--camera-iid',*backend_flags,'--denoise-aov',prefix])
        assert base.read_bytes()==guided.read_bytes(), 'AOV changed beauty samples'
        albedo=read_pfm(root/'guides.albedo.pfm'); normal=read_pfm(root/'guides.normal.pfm')
        coverage=albedo[:,:,0]/.4
        assert np.max(coverage)>.99 and np.min(coverage)==0
        assert np.any((coverage>.001)&(coverage<.999)), 'no partially covered pixel'
        np.testing.assert_allclose(albedo,coverage[:,:,None]*np.array([.4,.6,.8]),rtol=2e-6,atol=1e-7)
        assert np.all(np.linalg.norm(normal,axis=2)<=coverage+2e-6)
        assert np.max(normal[:,:,2])>.5
        sentinel=root/'existing.albedo.pfm'; sentinel.write_bytes(b'keep')
        run([exe,scene,root/'unwritten.pfm',1,1,2,'--denoise-aov',root/'existing'],False)
        assert sentinel.read_bytes()==b'keep' and not (root/'unwritten.pfm').exists()
        run([exe,scene,root/'overlap.albedo.pfm',1,1,2,'--denoise-aov',root/'overlap'],False)
        assert not (root/'overlap.albedo.pfm').exists()
        # Alpha candidates and light linking must use the same first hit and
        # leave the ordinary beauty untouched on each backend.
        (root/'opaque.pfm').write_bytes(b'Pf\n1 1\n-1.0\n'+struct.pack('<f',1))
        linked=root/'linked.rt'
        linked.write_text(SCENE+'''material lamp light 4 4 4
object key
quad lamp 5 0 2 1 0 0 0 -1 0
light-link key include foreground
opacity-map opaque.pfm
''',encoding='utf-8')
        run([exe,linked,root/'linked-base.pfm',8,354,4,'--camera-iid',*backend_flags])
        run([exe,linked,root/'linked-guide.pfm',8,354,4,'--camera-iid',*backend_flags,'--denoise-aov',root/'linked'])
        assert (root/'linked-base.pfm').read_bytes()==(root/'linked-guide.pfm').read_bytes()
        assert np.max(read_pfm(root/'linked.albedo.pfm'))>.1
        # Environment NEE must retain the same radiance and primary guides.
        run([exe,scene,root/'env-base.pfm',8,354,4,'--camera-iid',*backend_flags,'--env-nee'])
        run([exe,scene,root/'env-guide.pfm',8,354,4,'--camera-iid',*backend_flags,'--env-nee','--denoise-aov',root/'env'])
        assert (root/'env-base.pfm').read_bytes()==(root/'env-guide.pfm').read_bytes()
        assert np.max(read_pfm(root/'env.albedo.pfm'))>.1
        if args.dxr:
            for unsupported in ('--light-mix',):
                run([exe,scene,root/'unsupported.pfm',1,1,2,'--denoise-aov',root/'unsupported',unsupported],False)
                assert not (root/'unsupported.pfm').exists()
        print('same-sample', 'DXR' if args.dxr else 'CPU', 'denoise guides pass')


if __name__=='__main__': main()
