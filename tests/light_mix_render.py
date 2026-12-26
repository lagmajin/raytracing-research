"""Check real CPU Light Mix output, sharing, zero channels, and environment."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm


def run(args):
    p=subprocess.run([str(x) for x in args],capture_output=True,text=True)
    if p.returncode: raise RuntimeError(f'{args}: {p.stderr}')


def scene(a,b,shared=False):
    def material(name,value): return f'material {name} light {value[0]} {value[1]} {value[2]}\n'
    text=('size 16 16\ncamera 0 1 4.3 0 1 0 0 1 0 32\n'
          'material white diffuse .73 .73 .73\nmaterial red diffuse .65 .08 .06\n'
          'material blue diffuse .14 .25 .65\n')
    text+=material('lamp_a',a)
    if not shared: text+=material('lamp_b',b)
    text+=('object room\n'
           'quad white -1 0 1 2 0 0 0 0 -2\n'
           'quad white -1 0 -1 2 0 0 0 2 0\n'
           'quad red -1 0 1 0 0 -2 0 2 0\n'
           'quad white 1 0 -1 0 0 2 0 2 0\n'
           'quad white -1 2 -1 2 0 0 0 0 2\n'
           'sphere blue -.35 .4 0 .4\n'
           'object light_a\nquad lamp_a -.7 1.98 -.4 .5 0 0 0 0 .6\n'
           'object light_b\nquad '+('lamp_a' if shared else 'lamp_b')+' .2 1.98 -.4 .5 0 0 0 0 .6\n'
           'env .05 .06 .08\n'
           'light-link light_a include room\nlight-link light_b include room\n'
           'shadow-link light_a exclude room\n')
    return text


def main():
    mix=Path(sys.argv[1]).resolve(); renderer=Path(sys.argv[2]).resolve()
    composer=ROOT/'tools/light_mix_compose.py'
    original=[3,0,6]; tuned_a=[0,4,1]; tuned_b=[3,0,6]
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp); src=d/'shared.rt'; src.write_text(scene(original,original,True))
        out=d/'layers'
        run([mix,src,out,'128','7601','5'])
        manifest=json.loads((out/'manifest.json').read_text())
        assert len(manifest['lights'])==2
        assert [x['object'] for x in manifest['lights']]==['light_a','light_b']
        assert [x['rgb'] for x in manifest['lights']]==[original,original]
        # Baseline equals a direct render with the same seed and default IID camera.
        run([renderer,src,d/'direct.pfm','128','7601','5','--workers','1'])
        np.testing.assert_allclose(read_pfm(out/'beauty.pfm'),read_pfm(d/'direct.pfm'),atol=2e-6,rtol=2e-6)
        # Different colors are restored independently even when both emitters
        # shared one input material and its original green channel was zero.
        cfg=d/'tuned.json'; cfg.write_text(json.dumps({'objects':{'light_a':tuned_a,'light_b':tuned_b}}))
        run([sys.executable,composer,out,d/'tuned.pfm','--config',cfg])
        tuned=d/'separate.rt'; tuned.write_text(scene(tuned_a,tuned_b))
        run([renderer,tuned,d/'direct-tuned.pfm','128','7601','5','--workers','1'])
        reconstructed=read_pfm(d/'tuned.pfm'); direct=read_pfm(d/'direct-tuned.pfm')
        np.testing.assert_allclose(reconstructed,direct,atol=2e-6,rtol=2e-6)
        assert np.max(reconstructed[:,:,1]-read_pfm(out/'beauty.pfm')[:,:,1])>.001
        # Turning both emitters off preserves the independently stored environment.
        cfg.write_text(json.dumps({'objects':{'light_a':[0,0,0],'light_b':[0,0,0]}}))
        run([sys.executable,composer,out,d/'env.pfm','--config',cfg])
        np.testing.assert_allclose(read_pfm(d/'env.pfm'),read_pfm(out/'remainder.pfm')+read_pfm(out/'environment.pfm'),atol=1e-7,rtol=1e-7)
        assert np.max(read_pfm(d/'env.pfm'))>.001
        # Multiple bounces matter: a depth-2-only result differs from the
        # depth-5 reconstruction; the same scene is exercised for both.
        run([renderer,src,d/'direct-depth2.pfm','128','7601','2','--workers','1'])
        assert np.max(np.abs(read_pfm(d/'direct.pfm')-read_pfm(d/'direct-depth2.pfm')))>.001
        # A logical light object may span multiple emitter primitives.
        grouped=scene(original,original,True).replace('object light_b\n','object light_a\n').replace('light-link light_b include room\n','')
        group_scene=d/'grouped.rt'; group_scene.write_text(grouped)
        group_dir=d/'grouped-layers'; run([mix,group_scene,group_dir,'128','7601','5'])
        group_manifest=json.loads((group_dir/'manifest.json').read_text())
        assert [x['object'] for x in group_manifest['lights']]==['light_a','light_a']
        cfg.write_text(json.dumps({'objects':{'light_a':tuned_a}}))
        run([sys.executable,composer,group_dir,d/'group-tuned.pfm','--config',cfg])
        group_direct=d/'group-tuned.rt'; group_direct.write_text(grouped.replace('material lamp_a light 3 0 6','material lamp_a light 0 4 1'))
        run([renderer,group_direct,d/'group-direct.pfm','128','7601','5','--workers','1'])
        np.testing.assert_allclose(read_pfm(d/'group-tuned.pfm'),read_pfm(d/'group-direct.pfm'),atol=2e-6,rtol=2e-6)
        print('shared emitters, recoloring from zero, environment and multi-bounce checks passed')


if __name__=='__main__': main()
