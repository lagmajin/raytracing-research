"""Measure individual internal round trips with a near-normal parallel slab."""
from pathlib import Path
import tempfile
import sys
import numpy as np
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('tools','apps/ray_studio')]
from resident import Resident

with tempfile.TemporaryDirectory() as folder:
    scene=Path(folder)/'slab.rt'
    scene.write_text("""size 256 256
camera 0 0 2 0 0 0 0 1 0 3
material pane glass 1 1 1 2.5
material target light 1 1 1
env 0 0 0
triangle pane -4 -4 1 12 0 0 0 12 0
triangle pane -4 -4 .9 0 12 0 12 0 0
triangle target -4 -4 0 12 0 0 0 12 0
""")
    scene.with_suffix('.wfl').write_text('2 0 2\n'+'0 1 2 1 0 0 0 0 0 0 0 0 0 0 0 0\n'*2)
    R=((2.5-1)/(2.5+1))**2
    for api in ('dxr','vulkan'):
        for depth in ((3,5,7) if api=='dxr' else (3,5)):
            renderer=Resident()
            try:
                renderer.begin(scene,dict(backend=api,depth=depth),api,16)
                image=renderer.draw([0]*5,4,lambda *_:None)
                expected=(1-R)**2*sum(R**(2*j) for j in range((depth-1)//2))
                measured=np.mean(image,dtype=np.float64)
                print(api,depth,expected,measured,flush=True)
                assert abs(measured-expected)<.002
            finally:
                renderer.close()
