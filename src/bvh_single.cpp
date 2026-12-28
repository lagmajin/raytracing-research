#include "bvh8_kernel.hpp"
#include "bvh_bounds.hpp"
#include "bvh_primitives.hpp"
#ifdef RT_REPLAY
#include "replay.hpp"
#endif

namespace rt {
namespace {
// Per worker, hash pending child IDs to two-bit confidence counters.
// Collisions only affect hints, never ordering, pruning or hit results.
thread_local uint8_t history[4096]{};
unsigned slot(int id) { return (unsigned(id)*2654435761u)>>20; }

inline const Small8& readNode(const Scene& s,int id,Small8& scratch) {
    if(s.gridNodes.empty()) return s.compactNodes[id];
#if defined(__x86_64__) || defined(_M_X64)
    const auto& q=s.gridNodes[id];
    scratch.count=q.count;
    std::copy_n(q.child,8,scratch.child);
    for(int a=0;a<3;++a) {
        auto origin=_mm256_set1_ps(q.base[a]),step=_mm256_set1_ps(q.step[a]);
        auto unpack=[&](int i) {
            auto bytes=_mm_loadl_epi64(reinterpret_cast<const __m128i*>(q.plane[i]));
            auto codes=_mm256_cvtepi32_ps(_mm256_cvtepu8_epi32(bytes));
            return _mm256_add_ps(origin,_mm256_mul_ps(step,codes));
        };
        _mm256_storeu_ps(scratch.lo[a],unpack(a));
        _mm256_storeu_ps(scratch.hi[a],unpack(a+3));
    }
#else
    scratch=s.gridNodes[id].expand();
#endif
    return scratch;
}

template<bool useInterval,bool any,bool branches=false>
void walk(const Scene& s,const Ray& r,Hit& h,Stats& stats,Vec inv,const IntervalRay8* interval,int root=0,const detail::DiagonalRay* diag=nullptr) {
    // Keep the active child in a register. Only competing hits need a
    // stack slot. On ties, visit lanes in the original ascending order.
    // Interval entries already come from float lanes. Keep their exact
    // values without expanding each pending item from 8 to 16 bytes.
    using Entry=std::conditional_t<useInterval,float,double>;
    struct Work { int id; Entry t; };
    Small8 scratch;
    Work stack[Scene::stack8Capacity];
    int size=0,current=root;
    for(;;) {
        if(current>=0) {
            const Small8& n=readNode(s,current,scratch);
            stats.boxTests+=n.count;
            ++stats.packedVisits;
            stats.packedGroups+=1+(!useInterval && n.count>4);
            alignas(32) Entry entries[8];
            unsigned mask;
            if constexpr(useInterval) {
                ++stats.intervalMasks;
                mask=intervalMask8Impl<branches>(n,*interval,h.t,entries,s.branchSlabs.data(),diag,&stats);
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
#if defined(__x86_64__) || defined(_M_X64)
                // Overlap the nearest pending sibling with the active subtree.
                // Never interpret a negative inline leaf as an array index.
                if(s.prefetch8 && size>first) {
                    int sibling=stack[size-1].id;
                    bool issue=true;
                    if(s.history8) {
                        auto& score=history[slot(sibling)];
                        issue=score>=2;
                        if(score) --score;
                    }
                    if(!issue) ++stats.prefetchSkipped;
                    else if(sibling>=0 && !s.gridNodes.empty()) {
                        ++stats.prefetchIssued;
                        auto p=reinterpret_cast<const char*>(&s.gridNodes[sibling]);
                        _mm_prefetch(p,_MM_HINT_T0);
                        _mm_prefetch(p+64,_MM_HINT_T0);
                    } else if(sibling>=0) {
                        ++stats.prefetchIssued;
                        auto p=reinterpret_cast<const char*>(&s.compactNodes[sibling]);
                        _mm_prefetch(p,_MM_HINT_T0);
                        _mm_prefetch(p+64,_MM_HINT_T0);
                        _mm_prefetch(p+128,_MM_HINT_T0);
                        _mm_prefetch(p+192,_MM_HINT_T0);
                    } else if(!s.leanLeaves.empty()) {
                        ++stats.prefetchIssued;
                        auto p=reinterpret_cast<const char*>(&s.leanLeaves[s.leafBegin(~sibling)]);
                        _mm_prefetch(p,_MM_HINT_T0);
                        _mm_prefetch(p+64,_MM_HINT_T0);
                    }
                }
#endif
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
                int id;
                if(!s.leanLeaves.empty()) {
                    const auto& p=s.leanLeaves[first];
                    id=p.id;
                    stats.tested(id);
                    if(p.shape==Shape::Sphere)
                        found=detail::sphereDistance(s.primitives[id],r,h.t);
                    else
                        found=detail::faceDistanceImpl(p,p.shape,r,h.t,nullptr,nullptr,nullptr,
                                                       s.guardFaces ? &stats : nullptr,
                                                       s.leafMasks.empty()?nullptr:&s.leafMasks[first],&stats);
                } else if(!s.leafKeys.empty()) {
                    auto key=s.leafKeys[first];
                    id=key.id<0 ? ~key.id : key.id;
                    stats.tested(id);
                    if(key.shape==Shape::Sphere)
                        found=detail::sphereDistance(s.primitives[id],r,h.t);
                    else if(key.id<0)
                        found=detail::faceDistance(s.primitives[id],r,h.t,nullptr,nullptr,nullptr,
                                                   s.guardFaces ? &stats : nullptr);
                    else found=detail::leafDistance(s.leafFaces[first],key.shape,r,h.t,
                                                    s.guardFaces ? &stats : nullptr);
                } else {
                    id=s.order[first];
                    stats.tested(id);
                    const Primitive& p=s.primitives[id];
                    if(p.shape==Shape::Sphere) found=detail::sphereDistance(p,r,h.t);
                    else {
                        int face=s.faceIndex.empty() ? -1 : s.faceIndex[id];
                        found=detail::faceDistance(p,r,h.t,face>=0 ? &s.faceData[face] : nullptr,
                                                   nullptr,nullptr,s.guardFaces ? &stats : nullptr);
                    }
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
            if((any && !useInterval) || next.t<=h.t) {
                if(s.history8) {
                    auto& score=history[slot(next.id)];
                    score=uint8_t(std::min(3,score+2));
                }
                current=next.id;
                break;
            }
            ++stats.prunedEntries;
        }
    }
}

// Four neighboring camera rays share one node fetch. Divergent subtrees
// resume the ordinary four-box kernel, never a sparse ray vector.
#if defined(__x86_64__) || defined(_M_X64)
struct Quad {
    const Scene& scene;
    const Ray* rays;
    Hit* hits;
    Stats& stats;
    Vec inv[4];
    __m256d origin[3],scale[3],lower;

    void descend(int id) {
        Small8 scratch;
        const Small8& n=readNode(scene,id,scratch);
        ++stats.quadNodes;
        stats.quadBoxes+=n.count;
        stats.quadSaved+=4*((n.count+3)/4)-n.count;
        stats.packedVisits+=4;
        stats.packedGroups+=n.count;
        stats.boxTests+=4*n.count;
        struct Entry { double t; int child; };
        Entry list[4][8];
        int count[4]={};
        auto limit=_mm256_set_pd(hits[3].t,hits[2].t,hits[1].t,hits[0].t);
        for(int j=0;j<n.count;++j) {
            auto lo=lower,hi=limit;
            for(int a=0;a<3;++a) {
                auto x=_mm256_mul_pd(_mm256_sub_pd(_mm256_set1_pd(n.lo[a][j]),origin[a]),scale[a]);
                auto y=_mm256_mul_pd(_mm256_sub_pd(_mm256_set1_pd(n.hi[a][j]),origin[a]),scale[a]);
                lo=_mm256_max_pd(lo,_mm256_min_pd(x,y));
                hi=_mm256_min_pd(hi,_mm256_max_pd(x,y));
            }
            lo=_mm256_mul_pd(lo,_mm256_set1_pd(1.-16.*std::numeric_limits<double>::epsilon()));
            unsigned live=_mm256_movemask_pd(_mm256_cmp_pd(lo,hi,_CMP_LE_OQ));
            if(!live) continue;
            alignas(32) double t[4];
            _mm256_store_pd(t,lo);
            if(live==15 && !(count[0]|count[1]|count[2]|count[3])) {
                for(int r=0;r<4;++r) {
                    list[r][0]={t[r],n.child[j]};
                    count[r]=1;
                }
                continue;
            }
            for(int r=0;r<4;++r) if(live&(1u<<r)) {
                int pos=count[r]++;
                // Stable ascending entry order preserves singleton ties.
                while(pos && t[r]<list[r][pos-1].t) {
                    list[r][pos]=list[r][pos-1]; --pos;
                }
                list[r][pos]={t[r],n.child[j]};
            }
        }
        int k=0;
        while(k<count[0] && k<count[1] && k<count[2] && k<count[3]) {
            int child=list[0][k].child;
            if(child<0 || child!=list[1][k].child || child!=list[2][k].child ||
               child!=list[3][k].child) break;
            if(list[0][k].t>hits[0].t || list[1][k].t>hits[1].t ||
               list[2][k].t>hits[2].t || list[3][k].t>hits[3].t) break;
            descend(child);
            ++k;
        }
        for(int r=0;r<4;++r) for(int j=k;j<count[r];++j) {
            if(list[r][j].t>hits[r].t) { ++stats.prunedEntries; continue; }
            walk<false,false>(scene,rays[r],hits[r],stats,inv[r],nullptr,list[r][j].child);
        }
    }
};
#endif
} // namespace

void Scene::primaryQuad(const Ray* rays,Hit* hits,Stats& stats) const {
#if defined(__x86_64__) || defined(_M_X64)
    Quad q{*this,rays,hits,stats,{},{},{},{}};
    for(int r=0;r<4;++r) {
        hits[r]=Hit{};
        hits[r].t=rays[r].hi;
        if(!detail::rayInverse(rays[r],q.inv[r])) {
            for(int j=0;j<4;++j) intersect(rays[j],hits[j],stats,false,false,HitAttributes::Path);
            return;
        }
    }
    for(int a=0;a<3;++a) {
        q.origin[a]=_mm256_set_pd(rays[3].o[a],rays[2].o[a],rays[1].o[a],rays[0].o[a]);
        q.scale[a]=_mm256_set_pd(q.inv[3][a],q.inv[2][a],q.inv[1][a],q.inv[0][a]);
    }
    q.lower=_mm256_set_pd(rays[3].lo,rays[2].lo,rays[1].lo,rays[0].lo);
    ++stats.primaryQuads;
    stats.singleQueries+=4;
    q.descend(0);
    for(int r=0;r<4;++r) if(hits[r].primitive>=0) resolvePathHit(rays[r],hits[r],stats);
#else
    for(int j=0;j<4;++j) intersect(rays[j],hits[j],stats,false,false,HitAttributes::Path);
#endif
}

void walkSingle8(const Scene& s,const Ray& r,Hit& h,Stats& stats,bool any,
                 Vec inv,const IntervalRay8* interval) {
    ++stats.singleQueries;
    if(interval && !s.branchSlabs.empty()) {
        detail::DiagonalRay diag(r);
        if(any) walk<true,true,true>(s,r,h,stats,inv,interval,0,&diag);
        else walk<true,false,true>(s,r,h,stats,inv,interval,0,&diag);
    } else if(interval) {
        if(any) walk<true,true>(s,r,h,stats,inv,interval);
        else walk<true,false>(s,r,h,stats,inv,interval);
    } else {
        if(any) walk<false,true>(s,r,h,stats,inv,nullptr);
        else walk<false,false>(s,r,h,stats,inv,nullptr);
    }
}
} // namespace rt
