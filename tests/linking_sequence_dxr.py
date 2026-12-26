"""Check the existing four-light DXR sequence with linking enabled."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    exe=Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        scene=('size 8 8\ncamera 0 0 4 0 0 0 0 1 0 36\n'
               'material matte diffuse .7 .7 .7\nmaterial lamp light 1 1 1\n'
               'object receiver\nquad matte -2 -2 0 4 0 0 0 4 0\n')
        for i in range(4):
            scene+=f'object light{i}\nquad lamp {-1.5+i*.8} .2 2 .3 0 0 0 -.3 0\n'
        scene+='light-link light1 exclude receiver\n'
        source=root/'scene.rt'; source.write_text(scene,encoding='ascii')
        levels=root/'levels.txt'; levels.write_text(('1 2 3 4\n')*6,encoding='ascii')
        for policy in ('fresh','full'):
            prefix=root/policy
            result=subprocess.run([str(exe),str(source),str(prefix),'4','314','2',
                                   '--no-stats','--sequence',str(levels),policy,'0'],
                                  capture_output=True,text=True)
            if result.returncode: raise AssertionError(result.stderr)
            assert all((root/f'{policy}{i}.pfm').exists() for i in range(6))
            assert json.loads(Path(str(prefix)+'.json').read_text())['light_shadow_linking']
        assert (root/'fresh0.pfm').read_bytes()==(root/'full0.pfm').read_bytes()
        print('linked DXR fresh/full sequences agree on the initial frame')


if __name__=='__main__': main()
