"""Exercise batching, order, luminous faces, inline triangles and scalar diagnostics."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    scene = root/'many.rt'
    lines = ['size 64 64', 'camera 0 0 4 0 0 0 0 1 0 48',
             'material red diffuse .7 .15 .1','material white diffuse .6 .6 .6',
             'material source light 12 12 12']
    for i in range(40):
        x,y = i%8*.32-1.2, i//8*.32-.8
        (root/f'{i}.obj').write_text(
            f'v {x} {y} 0\nv {x+.3} {y} 0\nv {x} {y+.3} 0\n'
            'vn 0 .1 1\nf 1//1 2//1 3//1\n')
        color = 'red' if i%2 else 'white'
        lines.append(f'obj {color} {i}.obj 1 0 0 0 0 1 0 0 0 0 1 0')
    lines += ['triangle white -.4 -.5 -.2 .8 0 0 0 1 0 # behind the grid',
              'obj source 0.obj 1 0 0 0 0 1 0 0 0 0 1 0',
              'quad source -.5 1 1 1 0 0 0 -1 0']
    scene.write_text('\n'.join(lines))
    def render(fast):
        env = os.environ.copy()
        env.pop('RT_FAST_LOAD',None)
        if fast:
            env['RT_FAST_LOAD']='1'
        output = root/f'{fast}.pfm'
        result = subprocess.run([sys.argv[1],scene,output,'4','42','3'],env=env,capture_output=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        return output.read_bytes()
    assert render(False)==render(True)
    for bad in ('triangle white 0 0 0 1 0 0 0 1 0 extra','triangle white 0 0 0 0 0 0 0 0 0'):
        scene.write_text('\n'.join(lines+[bad]))
        for mode in (False,True):
            try:
                render(mode)
            except RuntimeError:
                continue
            raise AssertionError(bad)
print('Fast and scalar scene loads agree')
