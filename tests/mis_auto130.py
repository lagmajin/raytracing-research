"""No GPU required. Check ordering gates, model isolation and corrupted artifacts."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0,'experiments/renderer-performance')
import mis_auto130 as m

def pair(mode,t,mse,h):
    return [dict(mode=mode,ms=[t]*48,mse=mse,max_abs=2,sha256=h) for _ in range(2)]

base=pair('base',10.,1.,'a')
bound=pair('bound',9.8,1.,'a')
mis=pair('mis',9.6,.9,'b')
both=pair('both',9.3,.9,'b')
rows=base+bound+mis+both
assert m.choose(rows)=='both'
both[0]['mse']=1.1
assert m.choose(rows)=='mis'
mis[0]['ms']=[10.5]*48
assert m.choose(rows)=='bound'
bound[0]['sha256']='c'
assert m.choose(rows)=='base'
assert m.score([10.]*47+[1000.])==10.
with tempfile.TemporaryDirectory() as folder:
    path=Path(folder)
    binary=path/'base.bin'
    binary.write_bytes(b'test')
    obj=dict(mode='base',coeff=128,hashes={'base':m.digest(binary)},key=path.name)
    manifest=path/'selection.json'
    manifest.write_text(json.dumps(obj))
    assert m.load_profile(path)==obj
    binary.write_bytes(b'broken')
    assert m.load_profile(path) is None
    manifest.write_text('{')
    assert m.load_profile(path) is None
    binary.write_bytes(b'test')
    for k in (-1,257,True):
        manifest.write_text(json.dumps(dict(obj,coeff=k)))
        assert m.load_profile(path) is None
print('MIS selection and cache integrity tests passed')
# Invalidation on the actual benchmark build, optional because it needs DXC.
if '--build' in sys.argv:
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)
        scene='obj wall mesh.obj\nalbedo-map wall map.pfm\n'
        (path/(path.name+'.rt')).write_text(scene)
        (path/'small.rt').write_text(scene)
        (path/'mesh.obj').write_text('A')
        (path/'map.pfm').write_text('1')
        keys=[m.key_for('dxr',path,gpu) for gpu in ('card1','card2')]
        (path/'map.pfm').write_text('2')
        keys.append(m.key_for('dxr',path,'card1'))
        (path/'mesh.obj').write_text('B')
        keys.append(m.key_for('dxr',path,'card1'))
        assert len(set(keys))==4
    print('Adapter, mesh and albedo invalidation passed')
