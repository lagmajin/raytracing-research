#!/usr/bin/env python3
"""Toy update-budget model; synthetic measurements, not renderer timings."""
import argparse
import random
import time


def simulate(policy, seed, objects=64, frames=120, budget=8):
    rng=random.Random(seed)
    current=[0]*objects; cached=[0]*objects; age=[0]*objects; previous_hits=[0]*objects
    total_updates=stale_hits=visible_hits=0; priority_ns=0
    for frame in range(frames):
        # Object 0 becomes newly visible at frame 40 after moving while hidden.
        # Objects 1..7 remain visible; others move and remain mostly hidden.
        for i in range(objects):
            if rng.random() < (0.7 if i==0 else 0.25): current[i]+=1
            age[i]+=1
        hits=[0]*objects
        for i in range(1,8): hits[i]=8+rng.randrange(5)
        if frame>=40: hits[0]=40
        start=time.perf_counter_ns()
        if policy=='all': selected=list(range(objects))
        elif policy=='round': selected=[(frame*budget+i)%objects for i in range(budget)]
        elif policy=='hits':
            # Staleness prevents indefinite starvation, but is not proof of visibility.
            selected=sorted(range(objects),key=lambda i:(previous_hits[i]+age[i]*.25, -i),reverse=True)[:budget]
        else: raise ValueError('unknown policy')
        priority_ns+=time.perf_counter_ns()-start
        for i in selected:
            if cached[i]!=current[i]: total_updates+=1
            cached[i]=current[i]; age[i]=0
        for i in range(objects):
            visible_hits+=hits[i]
            if cached[i]!=current[i]: stale_hits+=hits[i]
        previous_hits=hits
    return dict(policy=policy,seed=seed,updates=total_updates,stale_hits=stale_hits,
                visible_hits=visible_hits,priority_ns=priority_ns)


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--seeds',type=int,default=5); a=p.parse_args()
    if a.seeds<1: p.error('--seeds must be positive')
    for seed in range(a.seeds):
        for policy in ('all','round','hits'): print(simulate(policy,seed))

if __name__=='__main__': main()
