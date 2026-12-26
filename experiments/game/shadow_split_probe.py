#!/usr/bin/env python3
"""Correctness probe for exact segment keys and split opaque visibility."""
from dataclasses import dataclass
import math


def blocked(segment, boxes):
    """2D closed segment and closed axis-aligned rectangles, double precision."""
    (x0,y0),(x1,y1)=segment
    for lo,hi in boxes:
        t0,t1=0.0,1.0
        for o,d,a,b in ((x0,x1-x0,lo[0],hi[0]),(y0,y1-y0,lo[1],hi[1])):
            if d==0:
                if o<a or o>b: break
            else:
                u,v=(a-o)/d,(b-o)/d
                if u>v: u,v=v,u
                t0=max(t0,u); t1=min(t1,v)
                if t0>t1: break
        else: return True
    return False


@dataclass
class Counters:
    static_queries: int = 0
    dynamic_queries: int = 0
    cache_hits: int = 0


class SplitVisibility:
    def __init__(self, static_boxes):
        self.static_boxes=tuple(static_boxes)
        self.cache={}
        self.counters=Counters()

    def replace_static(self, static_boxes):
        self.static_boxes=tuple(static_boxes)
        self.cache.clear()

    def visible(self, segment, dynamic_boxes):
        # Preserve endpoints exactly. No coordinate quantization or approximate sharing.
        segment=tuple(tuple(p) for p in segment)
        if len(segment)!=2 or any(len(p)!=2 or not all(math.isfinite(v) for v in p) for p in segment):
            raise ValueError('segment needs two finite 2D endpoints')
        if segment in self.cache:
            static_blocked=self.cache[segment]
            self.counters.cache_hits+=1
        else:
            static_blocked=blocked(segment,self.static_boxes)
            self.cache[segment]=static_blocked
            self.counters.static_queries+=1
        if static_blocked: return False
        self.counters.dynamic_queries+=1
        return not blocked(segment,dynamic_boxes)
