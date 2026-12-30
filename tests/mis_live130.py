"""Deterministic regression checks for the resident GPU timestamp controller."""
import sys
sys.path.insert(0,'experiments/renderer-performance')
from mis_live130 import select,monitor

def stream(m):
    return [[m]*8 for _ in range(6)]

assert select({0:stream(10),1:stream(9.95)},[0,1],0)==0
assert select({0:stream(10),1:stream(9)},[0,1],0)==1
assert select({0:stream(10),1:stream(9)},[0],0)==0
bad=stream(9)
for b in bad:
    b[-1]=18
assert select({0:stream(10),1:bad},[0,1],0)==0
p=dict(selected=0,median=10,eligible=[0,1],quality=[dict(sha='a'),dict(sha='a')])
current,history=monitor(lambda i:15 if i==0 else 12,p,6)
assert current==1 and sum('audit' in r for r in history)==1
transient=iter([22]*12+[10]*36)
assert not any('audit' in r for r in monitor(lambda i:next(transient),p,4)[1])
print('median, tail, eligibility, switching and transient checks passed')
assert sum(len(r['ms']) for r in history)==72
p['quality'][1]['sha']='b'
assert monitor(lambda i:15 if i==0 else 12,p,8)[0]==0
