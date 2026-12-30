"""Exercise yaw + parallax motion, hysteresis, timing order and quality gating."""
import sys
from types import SimpleNamespace
sys.path.insert(0,'experiments/renderer-performance')
from moving_policy130 import drive,pick,pose

assert pose(-1)[0]!=pose(1)[0] and pose(-1)[2]!=pose(1)[2]
assert pick([[[10.,10.]]*4,[[9.,9.]]*4],0)==1
assert pick([[[10.,10.]]*4,[[9.99,9.99]]*4],0)==0
assert pick([[[10.,10.]]*4,[[9.,9.]]*3+[[9.,17.]]],0)==0

def frame(slot,save,view):
    assert not save and len(view)==5
    return 10. if not slot else 9.

for allowed in ([0],[0,1]):
    result=drive(frame,SimpleNamespace(windows=16,verify=False),'test',dict(selected=0,eligible=allowed,quality=[dict(sha=0)]*2))
    trial=result['trials'][0]
    assert result['slot']==allowed[-1]
    assert len(trial['trace'])==256
    if len(allowed)==2:
        assert len(trial['events'])>=3
        first=[x[0] for x in trial['trace'][:16]]
        assert sum(first)==8 and sum(i for i,v in enumerate(first) if v)==60
print('Moving schedule tests passed')
