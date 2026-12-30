"""Compare every progressive GPU snapshot with and without CUDA semaphore sharing."""
import os
from pathlib import Path
import sys
import time

import numpy as np
import engine


def run(scene,api,ring):
    os.environ['RAY_STUDIO_RING'] = str(int(ring))
    session = engine.resident.Resident()
    elapsed = []
    frames = []
    try:
        session.begin(scene,dict(backend=api,depth=4,direct=True),api,1)
        assert bool(session.film.sync)==ring, 'Rebuild the native backend'
        for angle in (0,.01,-.01,.02,-.02,0):
            snapshots = []
            start = time.perf_counter()
            session.draw([angle,0,0,0,0],4,lambda i,x:snapshots.append(x))
            elapsed.append((time.perf_counter()-start)*1000)
            assert len(snapshots)==4
            # Verify outside the timer, after slot reuse.
            frames.extend(x.get() for x in snapshots)
        print(api,scene.name,ring,np.round(elapsed,2),np.median(elapsed[1:]),flush=True)
        return frames
    finally:
        session.close()


if __name__=='__main__':
    for api in ('dxr','vulkan'):
        for arg in sys.argv[1:]:
            scene = Path(arg).resolve(strict=True)
            reference = run(scene,api,False)
            actual = run(scene,api,True)
            for a,b in zip(reference,actual):
                assert np.isfinite(a).all()
                np.testing.assert_array_equal(a,b)
            print('exact snapshots',len(actual),flush=True)
            del reference,actual
