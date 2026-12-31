"""Exercise each custom route on an actual backend, without modifying sources."""
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import subprocess
import sys
import numpy as np
import engine
import studio_profiles as policy
from render import command


def smoke(api,studio_scene,pilots=False):
    for studio in ((True,) if pilots else (False,True)):
        scene=studio_scene if studio else engine.ROOT/'scenes/softbox_blocks.rt'
        opts=dict(orbit=[0,0,1,0,0],materials={},lights={},sky='',sky_scale=1)
        with TemporaryDirectory() as tmp, engine.edited(scene,opts,preview=True) as source:
            for route in (policy.PILOTS if pilots else policy.STUDIO if studio else policy.LOCAL):
                film=Path(tmp)/(route+'.pfm')
                a=SimpleNamespace(scene=source,backend=api,build=None,depth=4,seed=42,
                                  spp=12,guides=None,profile='custom',route=route)
                cmd,env=command(a,film,studio)
                ret=subprocess.run(cmd,cwd=engine.ROOT,env=env,capture_output=True)
                if ret.returncode:
                    raise RuntimeError((api,route,ret.stderr[-600:],ret.stdout[-300:]))
                image=engine.read_pfm(film)
                assert np.isfinite(image).all() and image.max()>0
                print(api,route,image.shape,flush=True)


if __name__=='__main__':
    smoke(sys.argv[1],Path(sys.argv[2]).resolve(strict=True),'--pilots' in sys.argv[3:])
