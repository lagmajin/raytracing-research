#!/usr/bin/env python3
"""Synthetic material-evaluation sharing; no ray tracing or GPU timings."""
import math
from time import perf_counter_ns

N=128
BLOCK=8

def reference(kind,i):
    if kind=='edge': return 0.1 if i<61 else 0.9
    if kind=='specular': return 0.1+0.9*math.exp(-((i-62.5)/1.5)**2)
    if kind=='wire': return 1.0 if i==62 else 0.0
    raise ValueError(kind)

def evaluate(kind, adaptive):
    start=perf_counter_ns(); out=[0.0]*N; calls=0
    for begin in range(0,N,BLOCK):
        first=reference(kind,begin); calls+=1
        if adaptive:
            last=reference(kind,begin+BLOCK-1); calls+=1
            if first!=last:
                out[begin]=first; out[begin+BLOCK-1]=last
                for i in range(begin+1,begin+BLOCK-1): out[i]=reference(kind,i); calls+=1
                continue
        for i in range(begin,begin+BLOCK): out[i]=first
    elapsed=perf_counter_ns()-start
    truth=[reference(kind,i) for i in range(N)]
    mse=sum((a-b)**2 for a,b in zip(out,truth))/N
    max_error=max(abs(a-b) for a,b in zip(out,truth))
    return calls,mse,max_error,elapsed

def main():
    for kind in ('edge','specular','wire'):
        for adaptive in (False,True):
            calls,mse,maximum,ns=evaluate(kind,adaptive)
            print(f'{kind} mode={"endpoint" if adaptive else "block"} calls={calls} baseline={N} mse={mse:.9g} max={maximum:.9g} time_ns={ns}')
if __name__=='__main__': main()
