"""Pose-local timing for the fixed Kitchen camera sweep (radians, scene units)."""
import hashlib
import json
import math

import numpy as np
from PIL import Image


def pose(t):
    return (.15*t,.035*math.sin(math.pi*t),.23*t,.025*t,-.06*t)


def pick(samples, incumbent):
    other=1-incumbent
    a,b=(np.asarray(samples[i]) for i in (incumbent,other))
    wins=(np.median(b,axis=1)<np.median(a,axis=1)).sum()
    if (wins>=3 and np.median(b)<.99*np.median(a)
            and np.percentile(b,95)<=1.05*np.percentile(a,95)):
        return other
    return incumbent


def display(a,path):
    x=np.maximum(0,a)
    x=x/(1+x)
    x=np.where(x<=.0031308,x*12.92,1.055*x**(1/2.4)-.055)
    Image.fromarray(np.rint(x*255).astype(np.uint8)).save(path)


def drive(frame,args,api,p):
    # Restrict movement to the baseline estimator: only vary witness culling.
    # Static learned coefficients do not imply quality at another pose.
    eligible=1 in p['eligible'] and p['quality'][1]['sha']==p['quality'][0]['sha']
    result={'checks':[], 'trials':[]}
    if args.verify:
        for t in (-1.,.5,1.):
            a,b=[frame(i,True,pose(t)) for i in (0,1)]
            hashes=[hashlib.sha256(x.tobytes()).hexdigest() for x in (a,b)]
            result['checks'].append(dict(t=t,sha=hashes,max_abs=float(np.max(abs(a-b)))))
            eligible &= hashes[0]==hashes[1]
    # Balanced pairs on adjacent frames. Each group covers the same mean
    # camera parameter for either method, even during monotonic motion.
    current=int(eligible and p['selected']==1)
    for automatic in ([False,True,True,False] if args.verify else [True]):
        for _ in range(8):
            frame(0,False,pose(-1.))
        trace=[]
        events=[]
        anchor=None
        cooldown=0
        last=None
        for j in range(args.windows):
            t0=2*j/args.windows-1
            audit=automatic and eligible and (last is None or
                (cooldown==0 and (abs(t0-last)>=.60 or abs(block/anchor-1)>.12)))
            samples=[[],[]]
            for pair in range(4):
                times=[[],[]]
                for lane in range(4):
                    index=j*16+4*pair+lane
                    t=2*index/(16*args.windows-1)-1
                    slot=((int(lane in (1,2))^(pair&1)) if audit else current if automatic else 0)
                    ms=frame(slot,False,pose(t))
                    times[slot].append(ms)
                    trace.append([slot,ms])
                if audit:
                    for i in range(2):
                        samples[i].append(times[i])
            block=float(np.median([x[1] for x in trace[-16:]]))
            cooldown=max(0,cooldown-1)
            if audit:
                current=pick(samples,current)
                anchor=float(np.median(samples[current]))
                events.append(dict(window=j,slot=current,t=t0))
                last=t0
                cooldown=3
        result['trials'].append(dict(auto=automatic,events=events,trace=trace))
    result['slot']=current
    if args.verify:
        a=frame(0,True,pose(1.))
        b=frame(current,True,pose(1.))
        if not np.array_equal(a,b):
            raise RuntimeError('end pose mismatch')
        for name,img in [('base',a),('auto',b)]:
            display(img,args.out/f'{api}-{name}.png')
        display(frame(0,True,pose(-1.)),args.out/f'{api}-start.png')
    return result
