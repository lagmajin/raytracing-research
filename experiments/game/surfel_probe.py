#!/usr/bin/env python3
"""Deterministic discrete surfel interpolation and temporal-lag counterexample."""
from dataclasses import dataclass
from time import perf_counter_ns

@dataclass(frozen=True)
class Surfel:
    x: float
    normal: int
    surface: int
    irradiance: float

def interpolate(query, surfels, respect_surface=False):
    numerator=denominator=0.0
    for s in surfels:
        if s.normal != query.normal or (respect_surface and s.surface != query.surface): continue
        weight=1.0/(abs(s.x-query.x)+0.01)
        numerator+=weight*s.irradiance; denominator+=weight
    return numerator/denominator if denominator else None

def experiment():
    start=perf_counter_ns()
    # Two near, same-facing surfaces on opposite sides of a thin wall.
    surfels=[Surfel(-.01,1,0,1.),Surfel(.01,1,1,0.),Surfel(0.,-1,2,.25)]
    prepare_ns=perf_counter_ns()-start
    q=Surfel(-.01,1,0,0.)
    start=perf_counter_ns(); mixed=interpolate(q,surfels); separated=interpolate(q,surfels,True)
    lookup_ns=perf_counter_ns()-start
    assert mixed is not None and separated==1.0 and mixed<1.0
    # Reference changes exactly on frame 2; fixed EMA (alpha=0.25) lags.
    exact=[0.,0.,1.,1.,1.,1.,0.,0.]
    history=0.; observed=[]
    for value in exact:
        history=.75*history+.25*value; observed.append(history)
    assert observed[2]<exact[2] and observed[6]>exact[6]
    return mixed,separated,exact,observed,prepare_ns,lookup_ns

if __name__=='__main__':
    mixed,separated,reference,history,prepare,lookup=experiment()
    print(f'thin_wall_mixed={mixed:.9f} surface_filtered={separated:.9f} reference=1')
    print('reference=',reference,'history=',history)
    print(f'prepare_ns={prepare} two_lookup_ns={lookup}')
