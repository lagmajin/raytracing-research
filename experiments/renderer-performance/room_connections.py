"""Full-trace versus whole receiver/emitter rejection at moving viewpoints."""
import json
import sys
from pathlib import Path
from room_beams import measure, path
from room_beam_cost import review
from room_shutter import native


def terminal_check(room):
    # Reuse independent full traces from the same immutable pinhole setup.
    file=Path('docs/measurements/room-connections-dxr-check.json')
    refs={r['offset']:r['reference'] for r in json.loads(file.read_text())[room]}
    rows=[]
    for i in range(len(path)):
        offsets=path[i:]+path[:i]
        r,_=native(room,'dxr','roomhq',6,offsets=offsets,still=True,stereo=False,connections='terminal')
        ref=refs[offsets[-1]]
        if r['sha256']!=ref:
            raise RuntimeError((room,offsets[-1],ref,r['sha256']))
        rows.append(dict(offset=offsets[-1],reference=ref,candidate=r['sha256']))
        print(room,offsets[-1],r['sha256'],flush=True)
    return rows


def check(room,api):
    options=dict(still=True,stereo=False)
    if api=='vulkan':
        options.update(ray_only=True,variant='roomprofile',openings=True,panels=True)
    rows=[]
    for i in range(len(path)):
        offsets=path[i:]+path[:i]
        hashes=[native(room,api,'roomhq',6,offsets=offsets,connections=b,**options)[0]['sha256']
                for b in (False,True)]
        if hashes[0]!=hashes[1]:
            raise RuntimeError((room,offsets[-1],hashes))
        rows.append(dict(offset=offsets[-1],reference=hashes[0],candidate=hashes[1]))
        print(room,api,offsets[-1],hashes[0],flush=True)
    if len(set(r['reference'] for r in rows))!=len(path):
        raise RuntimeError('camera did not move')
    return rows


if __name__=='__main__':
    for name in sys.argv[1:] or ['dxr','vulkan']:
        api,_,mode=name.partition('-')
        data={}
        for room in ('bathroom','kitchen'):
            if mode=='terminal-check' and api=='dxr':
                data[room]=terminal_check(room)
            elif mode=='check':
                data[room]=check(room,api)
            else:
                if mode=='terminal' and api!='dxr':
                    raise ValueError('terminal bounds require DXR depth 3')
                row=measure(room,api,'terminal' if mode=='terminal' else True)
                row['candidate_median']=row.pop('beam')
                row['cost']=review(row)
                row['cost']['candidate_mean']=row['cost'].pop('beam_mean')
                data[room]=row
        Path(f'docs/measurements/room-connections-{name}.json').write_text(
            json.dumps(data,indent=2)+'\n',newline='\n')
