#include "bvh8_kernel.hpp"
#include "bvh_primitives.hpp"
#ifdef RT_REPLAY
#include "replay.hpp"
#endif

namespace rt {
namespace {
template<bool useInterval,bool any>
void walk(const Scene& s,const Ray& r,Hit& h,Stats& stats,Vec inv,const IntervalRay8* interval) {
    // Keep the active child in a register. Only competing hits need a
    // stack slot. On ties, visit lanes in the original ascending order.
    struct Work { int id; double t; };
    Work stack[Scene::stack8Capacity];
    int size=0,current=0;
    for(;;) {
        if(current>=0) {
            const Small8& n=s.compactNodes[current];
            stats.boxTests+=n.count;
            ++stats.packedVisits;
            stats.packedGroups+=1+(!useInterval && n.count>4);
            alignas(32) double entries[8];
            unsigned mask;
            if constexpr(useInterval) {
                ++stats.intervalMasks;
                mask=intervalMask8Impl(n,*interval,h.t,entries);
            } else mask=maskKernel<true>(n,r,h.t,entries,inv);
            if(mask) {
                int j=detail::highestLane(mask);
                int first=size;
                // Until another child is found no stack memory is touched.
                while((mask&=~(1u<<j))!=0) {
                    int pos=size++;
                    if constexpr(!any) {
                        while(pos>first && stack[pos-1].t<entries[j]) {
                            stack[pos]=stack[pos-1];
                            --pos;
                        }
                    }
                    stack[pos]={n.child[j],entries[j]};
                    j=detail::highestLane(mask);
                }
                Work next{n.child[j],entries[j]};
                if constexpr(!any) {
                    if(size>first && stack[size-1].t<next.t) {
                        Work closest=stack[--size];
                        int pos=size++;
                        while(pos>first && stack[pos-1].t<next.t) {
                            stack[pos]=stack[pos-1];
                            --pos;
                        }
                        stack[pos]=next;
                        next=closest;
                    }
                }
                // The float mask compares against a rounded upper endpoint.
                // Match the generic stack's final double-precision recheck.
                if(!useInterval || next.t<=h.t) {
                    current=next.id;
                    continue;
                }
                ++stats.prunedEntries;
            }
        } else {
            int first=s.leafBegin(~current);
#ifdef RT_WITH_EMBREE
            if(stats.leafVisits) stats.leafVisits->push_back(first);
#endif
            ++stats.primitiveTests;
            bool found;
#ifdef RT_REPLAY
            if(pass==SkipShape) found=shapes.read(h);
            else
#endif
            {
                int id=s.order[first];
                stats.tested(id);
                const Primitive& p=s.primitives[id];
                if(p.shape==Shape::Sphere) found=detail::sphereDistance(p,r,h.t);
                else {
                    int face=s.faceIndex.empty() ? -1 : s.faceIndex[id];
                    found=detail::faceDistance(p,r,h.t,face>=0 ? &s.faceData[face] : nullptr,
                                               nullptr,nullptr,s.guardFaces ? &stats : nullptr);
                }
                if(found) {
                    ++stats.deferredHits;
                    h.primitive=id;
                }
#ifdef RT_REPLAY
                if(pass==Capture) shapes.record(found,h);
#endif
            }
            if(any && found) return;
        }
        for(;;) {
            if(!size) return;
            Work next=stack[--size];
            if((any && !useInterval) || next.t<=h.t) { current=next.id; break; }
            ++stats.prunedEntries;
        }
    }
}
} // namespace

void walkSingle8(const Scene& s,const Ray& r,Hit& h,Stats& stats,bool any,
                 Vec inv,const IntervalRay8* interval) {
    ++stats.singleQueries;
    if(interval) {
        if(any) walk<true,true>(s,r,h,stats,inv,interval);
        else walk<true,false>(s,r,h,stats,inv,interval);
    } else {
        if(any) walk<false,true>(s,r,h,stats,inv,nullptr);
        else walk<false,false>(s,r,h,stats,inv,nullptr);
    }
}
} // namespace rt
