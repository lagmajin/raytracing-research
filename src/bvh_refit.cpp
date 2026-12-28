#include "bvh_refit.hpp"
#include "bvh_compact.hpp"
#include "bvh_interval.hpp"
#include <stdexcept>

namespace rt {
namespace {

bool equal(Vec a,Vec b) { return a.x==b.x && a.y==b.y && a.z==b.z; }
Box laneBox(const Small8& n,int j) {
    return {{n.lo[0][j],n.lo[1][j],n.lo[2][j]},
            {n.hi[0][j],n.hi[1][j],n.hi[2][j]}};
}
Box merged(const Small8& n) {
    Box b=laneBox(n,0);
    for(int j=1;j<n.count;++j) b.add(laneBox(n,j));
    return b;
}
double area(const Box& b) {
    Vec d=b.hi-b.lo;
    return d.x*d.y+d.y*d.z+d.x*d.z;
}

// Monotonic directed conversion commutes with min and max. An internal
// union of stored float endpoints is already outward rounded, even after
// many changes. Do not add the primitive padding again at each level.
bool replace(Small8& parent,int j,const Box& child,MotionStats& stats) {
    Box old=laneBox(parent,j);
    if(equal(old.lo,child.lo) && equal(old.hi,child.hi)) return false;
    detail::setBounds(parent,j,child);
    ++stats.rewritten;
    return true;
}
void checkScene(const Scene& s) {
    if(!s.branchSlabs.empty())
        throw std::runtime_error("branch masks require static geometry");
    if(!s.compact || !s.eight || !s.inlineLeaves || s.tileBvh || s.compactNodes.empty() ||
       !s.emitterCdf.empty() || !s.segments.prefix.empty() || s.order.size()!=s.primitives.size())
        throw std::runtime_error("motion requires a built compact BVH8 without tiled, grid or clear-segment caches");
#ifdef RT_WITH_EMBREE
    if(s.embree) throw std::runtime_error("motion cannot update an Embree scene");
#endif
}
} // namespace

BvhMotion::BvhMotion(Scene& s,MotionPolicy mode,double maxAreaRatio,std::vector<MotionRange> bounds)
    : scene(s),policy(mode),threshold(maxAreaRatio),ranges(std::move(bounds)) {
    if(!(threshold>1) || !std::isfinite(threshold))
        throw std::runtime_error("invalid BVH area threshold");
    checkScene(s);
    if(mode==MotionPolicy::Swept) buildEnvelope();
    else {
        if(!ranges.empty()) throw std::runtime_error("motion ranges require swept bounds");
        index();
    }
}

// Keep every node and every test order fixed across the sequence. A
// primitive's endpoints are monotone functions of its origin under pure
// translation, so evaluating the componentwise extremes suffices.
void BvhMotion::buildEnvelope() {
    if(scene.bvhStats.maxLeaf!=1 || !scene.sphereBlocks.empty())
        throw std::runtime_error("swept motion needs singleton leaves without packet intersections");
    primitiveEdge.assign(scene.primitives.size(),0);
    std::vector<Box> boxes;
    boxes.reserve(ranges.size());
    for(size_t j=0;j<ranges.size();++j) {
        const auto& range=ranges[j];
        uint32_t id=range.primitive;
        if(id>=scene.primitives.size() || primitiveEdge[id] || scene.lightIndices[id]>=0)
            throw std::runtime_error("swept motion requires unique non-emissive primitive IDs");
        auto p=scene.primitives[id];
        for(int a=0;a<3;++a)
            if(!(range.origins.lo[a]<=p.p[a] && p.p[a]<=range.origins.hi[a]))
                throw std::runtime_error("swept range must contain the initial origin");
        p.p=range.origins.lo;
        Box b=p.bounds();
        p.p=range.origins.hi;
        b.add(p.bounds());
        for(int a=0;a<3;++a) {
            detail::outward(b.lo[a],true);
            detail::outward(b.hi[a],false);
        }
        boxes.push_back(b);
        primitiveEdge[id]=uint32_t(j)+1;
    }
    auto& nodes=scene.compactNodes;
    for(size_t i=nodes.size();i--;) {
        auto& n=nodes[i];
        for(int j=0;j<n.count;++j) {
            int c=n.child[j];
            if(c>=0) detail::setBounds(n,j,merged(nodes[c]));
            else {
                uint32_t index=primitiveEdge[scene.order[scene.leafBegin(~c)]];
                if(index) detail::setBounds(n,j,boxes[index-1]);
            }
        }
    }
    scene.intervalBounds=IntervalRay8::supported(merged(nodes.front()));
    revision=++scene.buildRevision;
}
void BvhMotion::index() {
    revision=scene.buildRevision;
    if(policy==MotionPolicy::Full || policy==MotionPolicy::Rebuild) return;
    const auto& nodes=scene.compactNodes;
    if(nodes.size()>(size_t(1)<<29)) throw std::runtime_error("motion edge overflow");
    primitiveEdge.resize(scene.primitives.size());
    parentEdge.resize(nodes.size());
    depth.resize(nodes.size());
    dirty.assign(nodes.size(),0);
    baseArea=0;
    // Both BVH8 builders emit parents before children. At most 24 SAH
    // levels are followed by median splits on an int-sized primitive array.
    for(uint32_t i=0;i<nodes.size();++i) {
        const auto& n=nodes[i];
        for(int j=0;j<n.count;++j) {
            uint32_t edge=i*8+uint32_t(j);
            int c=n.child[j];
            if(c>=0) {
                if(uint32_t(c)<=i || size_t(c)>=nodes.size() || size_t(depth[i])+1>=pending.size())
                    throw std::runtime_error("invalid compact tree order or depth");
                parentEdge[c]=edge;
                depth[c]=uint8_t(depth[i]+1);
                if(policy==MotionPolicy::Adaptive) baseArea+=area(laneBox(n,j));
            } else {
                int first=scene.leafBegin(~c),end=scene.leafEnd(~c,first);
                for(int a=first;a<end;++a) primitiveEdge[scene.order[a]]=edge;
            }
        }
    }
    currentArea=baseArea;
}

size_t BvhMotion::indexBytes() const {
    size_t bytes=sizeof(uint32_t)*(parentEdge.capacity()+primitiveEdge.capacity());
    bytes+=sizeof(uint8_t)*(depth.capacity()+dirty.capacity())+sizeof(MotionRange)*ranges.capacity();
    for(const auto& level:pending) bytes+=sizeof(uint32_t)*level.capacity();
    return bytes;
}

void BvhMotion::mark(uint32_t edge) {
    uint32_t i=edge>>3;
    if(!dirty[i]) {
        pending[depth[i]].push_back(i);
        deepest=std::max(deepest,int(depth[i]));
    }
    dirty[i]|=uint8_t(1u<<(edge&7));
}

void BvhMotion::updateLeaf(uint32_t i,int j,MotionStats& stats) {
    auto& n=scene.compactNodes[i];
    int ref=~n.child[j], first=scene.leafBegin(ref), end=scene.leafEnd(ref,first);
    int packet=scene.packetByFirst.empty() ? -1 : scene.packetByFirst[first];
    Box b=scene.primitives[scene.order[first]].bounds();
    for(int a=first+1;a<end;++a) b.add(scene.primitives[scene.order[a]].bounds());
    if(packet>=0) for(int a=first;a<end;++a) {
        const auto& p=scene.primitives[scene.order[a]];
        auto& block=scene.sphereBlocks[packet];
        block.x[a-first]=p.p.x; block.y[a-first]=p.p.y; block.z[a-first]=p.p.z;
    }
    ++stats.leafBounds;
    stats.primitiveBounds+=size_t(end-first);
    stats.packets+=packet>=0;
    // Even when this rounds back to the old box the sphere data above must
    // change, since its FP64 intersection can still move inside that box.
    Box old=laneBox(n,j);
    detail::setBounds(n,j,b);
    Box now=laneBox(n,j);
    stats.rewritten+=!equal(old.lo,now.lo) || !equal(old.hi,now.hi);
}
void BvhMotion::fullPass(MotionStats& stats) {
    auto& nodes=scene.compactNodes;
    stats.fullPass=true;
    if(policy==MotionPolicy::Adaptive) currentArea=0;
    for(size_t i=nodes.size();i--;) {
        auto& n=nodes[i];
        ++stats.visited;
        for(int j=0;j<n.count;++j) {
            if(n.child[j]<0) updateLeaf(uint32_t(i),j,stats);
            else {
                Box b=merged(nodes[n.child[j]]);
                replace(n,j,b,stats);
                if(policy==MotionPolicy::Adaptive) currentArea+=area(b);
            }
        }
    }
    scene.intervalBounds=IntervalRay8::supported(merged(nodes.front()));
}

void BvhMotion::sparsePass(MotionStats& stats) {
    auto& nodes=scene.compactNodes;
    for(;deepest>=0;--deepest) {
        auto& level=pending[deepest];
        for(uint32_t i:level) {
            const auto& n=nodes[i];
            ++stats.visited;
            for(int j=0;j<n.count;++j)
                if((dirty[i]&(1u<<j)) && n.child[j]<0) updateLeaf(i,j,stats);
            dirty[i]=0;
            Box b=merged(n);
            if(!i) {
                scene.intervalBounds=IntervalRay8::supported(b);
                continue;
            }
            uint32_t edge=parentEdge[i];
            auto& parent=nodes[edge>>3];
            int slot=int(edge&7);
            Box old=laneBox(parent,slot);
            if(replace(parent,slot,b,stats)) {
                if(policy==MotionPolicy::Adaptive) currentArea+=area(b)-area(old);
                mark(edge);
            }
        }
        level.clear();
    }
}

MotionStats BvhMotion::apply(const std::vector<Placement>& moves) {
    if(revision!=scene.buildRevision) throw std::runtime_error("stale motion index after scene build");
    checkScene(scene);
    MotionStats stats;
    for(size_t i=0;i<moves.size();++i) {
        auto [id,p]=moves[i];
        if(id>=scene.primitives.size() || (i && id<=moves[i-1].primitive))
            throw std::runtime_error("expected increasing valid primitive IDs");
        if(!std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(p.z))
            throw std::runtime_error("non-finite primitive translation");
        if(equal(p,scene.primitives[id].p)) continue;
        if(policy==MotionPolicy::Swept) {
            uint32_t j=primitiveEdge[id];
            if(!j) throw std::runtime_error("edit outside swept set");
            const auto& range=ranges[j-1].origins;
            for(int a=0;a<3;++a)
                if(p[a]<range.lo[a] || p[a]>range.hi[a])
                    throw std::runtime_error("edit outside swept bounds");
            ++stats.changed;
            continue;
        }
        auto check=scene.primitives[id];
        check.p=p;
        Box b=check.bounds();
        for(int a=0;a<3;++a)
            if(!(b.lo[a]>=-std::numeric_limits<float>::max() && b.hi[a]<=std::numeric_limits<float>::max()))
                throw std::runtime_error("translated bounds outside compact BVH range");
        ++stats.changed;
    }
    if(policy==MotionPolicy::Adaptive && baseArea>0) stats.areaRatio=currentArea/baseArea;
    if(!stats.changed) return stats;
    if(policy==MotionPolicy::Swept) {
        for(const auto& m:moves) scene.primitives[m.primitive].p=m.origin;
        return stats;
    }
    // Skip the edge queues for almost global motion. This only changes
    // how we recompute the same topology, not the rebuild threshold.
    const bool sparse=policy==MotionPolicy::Sparse ||
        (policy==MotionPolicy::Adaptive && stats.changed<scene.primitives.size()-scene.primitives.size()/10);
    bool hasTree=!scene.lightTree.empty(),lightMoved=false;
    for(const auto& move:moves) {
        auto& p=scene.primitives[move.primitive];
        if(equal(p.p,move.origin)) continue;
        p.p=move.origin;
        if(sparse) mark(primitiveEdge[move.primitive]);
        int light=scene.lightIndices[move.primitive];
        if(light>=0) {
            lightMoved=true;
            scene.lightInfo[light].center=p.center();
        }
    }
    if(sparse) sparsePass(stats);
    else if(policy!=MotionPolicy::Rebuild) fullPass(stats);
    if(policy==MotionPolicy::Adaptive && baseArea>0) stats.areaRatio=currentArea/baseArea;
    // Area is a quality heuristic, not a guarantee on traversal cost.
    if(policy==MotionPolicy::Rebuild || stats.areaRatio>threshold) {
        scene.build();
        index();
        stats.rebuilt=true;
    }
    if(hasTree && (lightMoved || stats.rebuilt)) scene.buildLightTree();
    return stats;
}
} // namespace rt
