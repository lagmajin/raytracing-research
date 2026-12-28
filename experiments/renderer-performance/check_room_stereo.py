"""Check the path selector and eviction on an actual room after room_stereo.py."""
import json
from pathlib import Path

from room_stereo import render_path, reuse_count

if __name__=='__main__':
    assert reuse_count([0,1,0,2,1])==1
    assert reuse_count([0,.032,.03200001])==0
    for api in ('dxr','vulkan'):
        ref=json.loads(Path(f'docs/measurements/room-stereo-{api}.json').read_text())
        for path,hits in [([-.032,0,.032],0), ([-.032,0,.032,0,.032],2)]:
            result,_=render_path('bathroom',api,path)
            assert result['cold_hits']==hits
            assert result['sha256']==ref['bathroom'][1]['full_sha256']
            if api=='vulkan':
                assert ('primary_cache_bytes' in result)==bool(hits)
            print(api,path,hits,result['sha256'],flush=True)
