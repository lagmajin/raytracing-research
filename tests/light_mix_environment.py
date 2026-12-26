"""CPU/DXR Light Mix environment layers, v1 compatibility and validation."""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm


def invoke(args,ok=True):
    p=subprocess.run([str(x) for x in args],capture_output=True,text=True)
    if (p.returncode==0)!=ok:
        raise AssertionError(f'{args}: {p.stdout}\n{p.stderr}')
    return p


def write_pfm(path,data):
    data=np.asarray(data,dtype='<f4')
    h,w=data.shape[:2]
    path.write_bytes(f'PF\n{w} {h}\n-1.0\n'.encode('ascii')+np.ascontiguousarray(data[::-1]).tobytes())


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('renderer',type=Path)
    parser.add_argument('--dxr',action='store_true')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp); renderer=args.renderer.resolve(); composer=ROOT/'tools/light_mix_compose.py'
        (root/'card.mtlx').write_text('<materialx><constant name="card"><input name="value" type="color3" value="0.25,0.5,0.75"/></constant></materialx>',encoding='utf-8')
        scene='''size 12 8
camera 0 0 4 0 0 0 0 1 0 40
material card materialx card.mtlx card
material lamp light 3 2 1
object card
quad card -3 -3 0 3 0 0 0 6 0
object lamp
quad lamp 30 0 0 1 0 0 0 1 0
env .1 .2 .3
'''
        flags=['--light-mix'] if args.dxr else []
        def render(name,text,spp=128):
            src=root/(name+'.rt'); src.write_text(text,encoding='utf-8')
            out=root/name
            invoke([renderer,src,out,spp,394,3,*flags])
            return out
        def compose(folder,name,config=None,extra=(),ok=True):
            out=root/(name+'.pfm'); cmd=[sys.executable,composer,folder,out]
            if config is not None:
                cfg=root/(name+'.json'); cfg.write_text(json.dumps(config),encoding='utf-8')
                cmd+=['--config',cfg]
            invoke([*cmd,*extra],ok)
            return out

        out=render('mixed',scene)
        meta=json.loads((out/'manifest.json').read_text(encoding='utf-8'))
        assert meta['format']=='rt-light-mix-v2' and meta['environment']=='environment.pfm',meta
        env=read_pfm(out/meta['environment']); rest=read_pfm(out/meta['remainder'])
        beauty=read_pfm(out/'beauty.pfm'); light=read_pfm(out/meta['lights'][0]['file'])
        assert np.max(env)>.05 and np.max(rest)>.05,(env,rest)
        expected=rest+env+light*np.asarray(meta['lights'][0]['rgb'])
        np.testing.assert_allclose(beauty,expected,rtol=3e-6,atol=3e-6)
        np.testing.assert_allclose(read_pfm(compose(out,'default')),beauty,rtol=3e-6,atol=3e-6)

        # The explicit environment override is independent of unlit remainder.
        cfg={'environment':[2,0,.5], 'remainder':[.25,.5,2]}
        adjusted=read_pfm(compose(out,'adjusted',cfg))
        expected=rest*np.array(cfg['remainder'])+env*np.array(cfg['environment'])+light*np.array(meta['lights'][0]['rgb'])
        np.testing.assert_allclose(adjusted,expected,rtol=3e-6,atol=3e-6)
        np.testing.assert_array_equal(adjusted,read_pfm(compose(out,'adjusted-stream',cfg,['--stream'])))
        # Old remainder-only edits still affect the environment by default.
        old_cfg={'remainder':[.5,0,1.5]}
        expected=(rest+env)*np.array(old_cfg['remainder'])+light*np.array(meta['lights'][0]['rgb'])
        np.testing.assert_allclose(read_pfm(compose(out,'old-settings',old_cfg)),expected,rtol=3e-6,atol=3e-6)
        animation={'keyframes':[{'time':0,'environment':[0,0,0]}, {'time':2,'environment':[2,2,2]}]}
        np.testing.assert_allclose(read_pfm(compose(out,'midpoint',animation,['--time','1'])),beauty,rtol=3e-6,atol=3e-6)

        # The unlit residual must not be recovered by subtracting a bright
        # environment from the total: float32 rounding can erase it.
        bright=render('bright-environment',scene.replace('env .1 .2 .3','env 33554432 33554432 33554432'))
        bright_env=read_pfm(bright/'environment.pfm')
        bright_rest=read_pfm(bright/'remainder.pfm')
        assert np.max(bright_env)>1e6 and np.max(bright_rest)>.05
        np.testing.assert_allclose(bright_rest,rest,rtol=1e-6,atol=1e-6)

        # The linked alpha shader must preserve the same separated environment
        # and unlit values; this opaque map does not change scene visibility.
        (root/'opaque.pfm').write_bytes(b'Pf\n1 1\n-1.0\n'+struct.pack('<f',1))
        linked=render('linked-alpha',scene+'light-link lamp include card\nopacity-map opaque.pfm\n')
        np.testing.assert_allclose(read_pfm(linked/'environment.pfm'),env,rtol=1e-6,atol=1e-6)
        np.testing.assert_allclose(read_pfm(linked/'remainder.pfm'),rest,rtol=1e-6,atol=1e-6)
        np.testing.assert_allclose(read_pfm(compose(linked,'linked-adjusted',cfg)),adjusted,rtol=3e-6,atol=3e-6)

        # Environment must also contain an HDR map reached through a mirror.
        write_pfm(root/'map.pfm',np.array([[[.4,.2,.1],[.1,.3,.5]]]))
        mirror='''size 1 1
camera 0 0 4 0 0 0 0 1 0 .1
material mirror mirror .9 .9 .9
object receiver
quad mirror -2 -2 0 4 0 0 0 4 0
envmap map.pfm 1
'''
        mirror_out=render('mirror',mirror,256)
        mirror_env=read_pfm(mirror_out/'environment.pfm')
        mirror_rest=read_pfm(mirror_out/'remainder.pfm')
        assert np.min(mirror_env)>.01 and np.max(np.abs(mirror_rest))<1e-6,(mirror_env,mirror_rest)
        np.testing.assert_allclose(read_pfm(compose(mirror_out,'mirror-adjusted',{'environment':[0,2,0]})),
                                   mirror_env*np.array([0,2,0]),atol=1e-6,rtol=1e-6)

        # Legacy v1 keeps its combined remainder and rejects environment edits.
        legacy=root/'legacy'; legacy.mkdir()
        write_pfm(legacy/'rest.pfm',np.array([[[.25,.5,.75]]]))
        (legacy/'manifest.json').write_text(json.dumps({'format':'rt-light-mix-v1','width':1,'height':1,
                                                        'remainder':'rest.pfm','lights':[]}),encoding='utf-8')
        np.testing.assert_allclose(read_pfm(compose(legacy,'legacy-default')),read_pfm(legacy/'rest.pfm'))
        compose(legacy,'legacy-invalid',{'environment':[1,1,1]},ok=False)
        assert not (root/'legacy-invalid.pfm').exists()

        # A v2 environment file is required and must contain finite values.
        damaged=root/'damaged'; shutil.copytree(out,damaged)
        env_path=damaged/meta['environment']; env_path.unlink()
        compose(damaged,'missing-env',ok=False)
        assert not (root/'missing-env.pfm').exists()
        write_pfm(env_path,np.full(env.shape,np.nan))
        compose(damaged,'nonfinite-env',ok=False)
        assert not (root/'nonfinite-env.pfm').exists()
        print('Light Mix environment separation, editing and compatibility passed')


if __name__=='__main__': main()
