"""GPU smoke test. Run from the repo root after building the GPU backends."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

import engine


def check(api, scene):
    opts = dict(backend=api,depth=4)
    studio = scene.with_suffix('.wfl').exists()
    live = engine.resident.Resident()
    try:
        live.begin(scene,opts,'test',2)
        pid = live.proc.pid
        batches = []
        def record(_,rgb):
            batches.append(rgb)
        live.draw([0]*5,2,record)
        live.draw([.035,0,0,0,0],1,record)
        live.draw([0]*5,1,record)
        assert live.proc.pid==pid
        assert not np.array_equal(batches[0],batches[1]), 'No new samples'
        assert not np.array_equal(batches[0],batches[2]), 'Camera did not move'
        np.testing.assert_array_equal(batches[0],batches[3])
    finally:
        live.close()
    with TemporaryDirectory() as tmp:
        layers = engine.resident.transport(scene,Path(tmp),opts,4)
        assert len([k for k in layers if k.startswith('light')])>=2
        assert all(np.isfinite(v).all() for v in layers.values())
        total = sum(v for k,v in layers.items() if k.startswith('aov_'))
        if studio:
            total += layers['remainder']
            assert layers['remainder'].min()>-1e-4
        np.testing.assert_allclose(total,layers['Beauty'],atol=1e-4,rtol=1e-5)
        print(api,scene.name,'max linear error',abs(total-layers['Beauty']).max())
    if not studio:
        with TemporaryDirectory() as tmp:
            layers = engine.resident.transport(scene,Path(tmp),opts,4,guides=True)
    assert np.max(layers['albedo'])>0 and np.max(abs(layers['normal']))>0


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('api',choices=('dxr','vulkan'))
    parser.add_argument('scene',type=Path,nargs='?',default=Path('scenes/softbox_blocks.rt'))
    args = parser.parse_args()
    check(args.api,args.scene.resolve(strict=True))
