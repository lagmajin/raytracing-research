#include "rt.hpp"
#include "bvh_compact.hpp"
#include "bvh_branch.hpp"
#include <type_traits>
#include <stdexcept>

namespace rt {
namespace {

int leaf(const Scene& scene,const Node& n,int id) {
    return scene.inlineLeaves ? ~((n.begin<<scene.leafBits)|(n.end-n.begin-1)) : ~id;
}
void copyBox(Node8& result,int j,const Node& n) {
    for(int a=0;a<3;a++) {
        result.lo[a][j]=n.box.lo[a];
        result.hi[a][j]=n.box.hi[a];
    }
}
void copyBox(Small8& result,int j,const Node& n) {
    detail::setBounds(result,j,n.box);
}

// Cost[k] for k >= 2 excludes the current node, and is the minimum cost
// of exposing k children to a wide parent. Cost[1] materializes a node
// (or a direct reference for a leaf). Primitive costs do not depend on
// the grouping of an already built binary tree.
struct Plan {
    double cost[9];
    unsigned char left[9]{},best=1;
    Plan() { std::fill_n(cost,9,INFINITY); }
    int split(int k) const { return left[k]; }
};

// The parent is the sole consumer of a subtree's costs. Only the
// reconstruction choices survive the return from that subtree.
struct Choices {
    unsigned char left[7]{},best=1;
    int split(int k) const { return left[k-2]; }
};

struct Costs {
    double value[9];
    int nodes[9],limit;
};

template<bool stream>
struct WideBuilder {
    using Entry=std::conditional_t<stream,Choices,Plan>;
    Scene& scene;
    std::vector<Entry> plans;

    explicit WideBuilder(Scene& s) : scene(s),plans(s.nodes.size()) {
        // The temporary geometry/sweep buffers no longer exist here.
        s.bvhStats.packPlanBytes=plans.capacity()*sizeof(Entry);
        s.bvhStats.scratchBytes=std::max(s.bvhStats.scratchBytes,s.bvhStats.packPlanBytes);
    }

    bool planAll() {
        // All children follow their parents in the binary tree.
        for(int id=int(plans.size())-1;id>=0;--id) {
            const auto& n=scene.nodes[id];
            auto& p=plans[id];
            if(n.left<0) { p.cost[1]=0; continue; }
            const auto& l=plans[n.left];
            const auto& r=plans[n.right];
            auto d=n.box.hi-n.box.lo;
            const double area=d.x*d.y+d.y*d.z+d.z*d.x;
            scene.bvhStats.packTransitions+=28;
            for(int k=2;k<=8;++k) {
                for(int i=1;i<k;++i) {
                    double v=l.cost[i]+r.cost[k-i];
                    if(v<p.cost[k]) {
                        p.cost[k]=v;
                        p.left[k]=static_cast<unsigned char>(i);
                    }
                }
                double cost=p.cost[k]+area*(k>4 ? 1+scene.bvhBuild.packCost : 1);
                if(cost<p.cost[1]) {
                    p.cost[1]=cost;
                    p.best=static_cast<unsigned char>(k);
                }
            }
            // Unrepresentable areas cannot be ranked reliably.
            if(!std::isfinite(p.cost[1])) return false;
        }
        return true;
    }

    bool planSubtree(int id,Costs& out) {
        const auto& n=scene.nodes[id];
        if(n.left<0) {
            out.value[1]=0;
            out.nodes[1]=0;
            out.limit=1;
            return true;
        }
        Costs l,r;
        if(!planSubtree(n.left,l) || !planSubtree(n.right,r)) return false;
        auto& choices=plans[id];
        auto d=n.box.hi-n.box.lo;
        const double area=d.x*d.y+d.y*d.z+d.z*d.x;
        out.value[1]=INFINITY;
        // Only states exposing at most the number of descendant leaves
        // can be reached. Iterate valid partitions in the original tie order.
        out.limit=std::min(8,l.limit+r.limit);
        for(int k=2;k<=out.limit;++k) {
            int first=std::max(1,k-r.limit),last=std::min(k-1,l.limit);
            scene.bvhStats.packTransitions+=last-first+1;
            double best=INFINITY;
            for(int i=first;i<=last;++i) {
                double v=l.value[i]+r.value[k-i];
                if(v<best) {
                    best=v;
                    choices.left[k-2]=static_cast<unsigned char>(i);
                }
            }
            out.value[k]=best;
            int split=choices.split(k);
            out.nodes[k]=split ? l.nodes[split]+r.nodes[k-split] : 0;
            double cost=best+area*(k>4 ? 1+scene.bvhBuild.packCost : 1);
            if(cost<out.value[1]) {
                out.value[1]=cost;
                choices.best=static_cast<unsigned char>(k);
            }
        }
        if(!std::isfinite(out.value[1])) return false;
        out.nodes[1]=1+out.nodes[choices.best];
        return true;
    }

    auto& destination() {
        if constexpr(stream) return scene.compactNodes;
        else return scene.packed;
    }

    int write(int root,int& capacity) {
        auto& result=destination();
        int index=int(result.size());
        result.emplace_back();
        std::conditional_t<stream,Small8,Node8> dst;
        int maxChild=1;
        auto emit=[&](auto&& self,int id,int k)->void {
            const auto& n=scene.nodes[id];
            if(k>1) {
                int left=plans[id].split(k);
                self(self,n.left,left);
                self(self,n.right,k-left);
                return;
            }
            int j=dst.count++;
            copyBox(dst,j,n);
            if(n.left<0) dst.child[j]=leaf(scene,n,id);
            else {
                int need=0;
                dst.child[j]=write(id,need);
                maxChild=std::max(maxChild,need);
            }
        };
        emit(emit,root,plans[root].best);
        // A near-first permutation can leave every sibling on the stack.
        capacity=dst.count-1+maxChild;
        result[index]=dst;
        return index;
    }

    bool build() {
        if constexpr(stream) {
            Costs root;
            if(!planSubtree(0,root)) return false;
            // Count actual materialized nodes in the winning plan. A tree
            // consisting of just one leaf still needs a root for traversal.
            destination().reserve(std::max(1,root.nodes[1]));
        } else if(!planAll()) return false;
        write(0,scene.bvhStats.packStack);
        if(scene.bvhStats.packStack<=Scene::stack8Capacity) return true;
        destination().clear();
        return false;
    }
};
} // namespace

void Scene::packByArea() {
    if(bvhBuild.streamPack ? WideBuilder<true>(*this).build() : WideBuilder<false>(*this).build()) return;
    bvhStats.packFallback=true;
    pack8(0);
}

int Scene::pack8(int root) {
    int index=int(packed.size());
    packed.emplace_back();
    Node8 result;
    auto gather=[&](auto&& self,int id,int depth)->void {
        const Node& n=nodes[id];
        if(n.left>=0 && depth<3) {
            self(self,n.left,depth+1);
            self(self,n.right,depth+1);
            return;
        }
        int j=result.count++;
        copyBox(result,j,n);
        if(n.left<0) result.child[j]=leaf(*this,n,id);
        else result.child[j]=pack8(id);
    };
    gather(gather,root,0);
    packed[index]=result;
    return index;
}

void Scene::packSpheres() {
    packetByFirst.assign(order.size(),-1);
    sphereBlocks.clear();
    if(!avx || !eight) return;
    auto pack=[&](const auto& tree) {
        for(const auto& node:tree) for(int j=0;j<node.count;j++) {
            if(node.child[j]>=0) continue;
            int ref=~node.child[j];
            int first=leafBegin(ref);
            int count=leafEnd(ref,first)-first;
            if(count<minLanes || count>4) continue;
            Sphere4 block;
            bool all=true;
            for(int i=0;i<count;i++) {
                const auto& pr=primitives[order[first+i]];
                if(pr.shape!=Shape::Sphere) { all=false; break; }
                block.x[i]=pr.p.x; block.y[i]=pr.p.y; block.z[i]=pr.p.z;
                block.r2[i]=pr.radius*pr.radius;
            }
            if(all) {
                packetByFirst[first]=int(sphereBlocks.size());
                sphereBlocks.push_back(block);
            }
        }
    };
    if(!tiledNodes.empty()) pack(tiledNodes);
    else if(compact) pack(compactNodes);
    else pack(packed);
}
Small8 Grid8::expand() const {
    Small8 n;
    n.count=count;
    for(int j=0;j<count;++j) {
        n.child[j]=child[j];
        for(int a=0;a<3;++a) {
            n.lo[a][j]=base[a]+step[a]*plane[a][j];
            n.hi[a][j]=base[a]+step[a]*plane[a+3][j];
        }
    }
    return n;
}

void Scene::packGrid8() {
    std::vector<Grid8> dst(compactNodes.size());
    for(size_t i=0;i<dst.size();++i) {
        const auto& n=compactNodes[i];
        auto& q=dst[i];
        q.count=n.count;
        std::copy_n(n.child,n.count,q.child);
        for(int a=0;a<3;++a) {
            float low=*std::min_element(n.lo[a],n.lo[a]+n.count);
            float high=*std::max_element(n.hi[a],n.hi[a]+n.count);
            q.base[a]=low;
            if(low==high) continue;
            // Leave one code for rounding at the upper edge. Check both
            // fused and separate multiply/add before releasing the FP32 BVH.
            float step=q.step[a]=std::nextafter(float((double(high)-low)/254),INFINITY);
            if(!(step>0) || !std::isfinite(step*255))
                throw std::runtime_error("BVH8 grid range unsupported");
            for(int j=0;j<n.count;++j) for(int side=0;side<2;++side) {
                float x=side ? n.hi[a][j] : n.lo[a][j];
                int k=std::clamp(int((double(x)-low)/step),0,255);
                for(;;k+=side ? 1 : -1) {
                    if(k<0 || k>255) throw std::runtime_error("BVH8 grid cannot enclose bound");
                    volatile float product=step*k;
                    float y=low+product,z=std::fma(step,float(k),low);
                    if(!std::isfinite(y) || !std::isfinite(z))
                        throw std::runtime_error("BVH8 grid endpoint overflow");
                    if(side ? std::min(y,z)>=x : std::max(y,z)<=x) break;
                }
                q.plane[a+3*side][j]=uint8_t(k);
            }
        }
    }
    gridNodes.swap(dst);
    std::vector<Small8>().swap(compactNodes);
}

void Scene::cacheLeafFaces(bool lean) {
    if(lean) {
        leanLeaves.resize(order.size());
        for(size_t i=0;i<order.size();++i) {
            int id=order[i];
            const auto& p=primitives[id];
            leanLeaves[i]={id,p.shape,p.p,p.u,p.v};
        }
        return;
    }
    leafKeys.resize(order.size());
    leafFaces.resize(order.size());
    for(size_t i=0;i<order.size();++i) {
        int id=order[i];
        const auto& p=primitives[id];
        leafKeys[i]={id,p.shape};
        if(p.shape==Shape::Sphere) continue;
        int f=faceIndex.empty() ? -1 : faceIndex[id];
        if(f<0) {
            // Retain the original predicate for uncached/degenerate faces.
            leafKeys[i].id=~id;
            continue;
        }
        const auto& d=faceData[f];
        leafFaces[i]={p.p,d.cr,d.uu,d.uv,p.u,p.v,d.vv,d.det};
    }
}

// Two levels per cluster. Keep child lane order and leaf IDs unchanged.
void Scene::buildBranchSlabs(bool projectTriangles) {
    if(projectTriangles && leanLeaves.empty())
        throw std::logic_error("triangle projections require lean leaves");
    // clusterCompact numbers parents before children. Only retain the
    // strongest diagonal when it trims a substantial fraction of a lane.
    if(compactNodes.size()>(UINT32_MAX>>3)) throw std::length_error("branch slab index overflow");
    using R=detail::DiagonalRange;
    std::vector<std::array<R,6>> ranges(compactNodes.size());
    branchSlabs.clear();
    for(size_t i=compactNodes.size();i--;) {
        auto& n=compactNodes[i];
        for(int j=0;j<n.count;++j) {
            int child=n.child[j];
            if(child>=0 && (size_t(child)<=i || size_t(child)>=compactNodes.size()))
                throw std::logic_error("branch masks need parent-first BVH8");
        }
        n.cut=n.cutLanes=0;
        double best=0;
        int axis=-1;
        for(int k=0;k<6;++k) {
            auto& all=ranges[i][k];
            double score=0;
            unsigned lanes=0;
            for(int j=0;j<n.count;++j) {
                auto box=detail::projectBox(n,j,k);
                int child=n.child[j];
                auto exact=child<0 ? box : ranges[child][k];
                if(projectTriangles && child<0)
                    exact=detail::projectTriangle(leanLeaves[leafBegin(~child)],k,box);
                all.lo=std::min(all.lo,exact.lo);
                all.hi=std::max(all.hi,exact.hi);
                if((child>=0 || projectTriangles) && box.hi>box.lo) {
                    double gain=1-(exact.hi-exact.lo)/(box.hi-box.lo);
                    if(gain>=0.25) {
                        lanes|=1u<<j;
                        score+=gain;
                    }
                }
            }
            if(score>best) {best=score;axis=k;n.cutLanes=lanes;}
        }
        if(axis<0) continue;
        BranchSlab slab;
        for(int j=0;j<n.count;++j) {
            int child=n.child[j];
            if(child<0 && !projectTriangles) {
                slab.lo[j]=-INFINITY;
                slab.hi[j]=INFINITY;
            } else {
                auto range=child<0 ? detail::projectTriangle(leanLeaves[leafBegin(~child)],axis,detail::projectBox(n,j,axis))
                                   : ranges[child][axis];
                slab.lo[j]=std::nextafter(float(range.lo),-INFINITY);
                slab.hi[j]=std::nextafter(float(range.hi),INFINITY);
            }
        }
        branchSlabs.push_back(slab);
        n.cut=(uint32_t(branchSlabs.size())<<3)|unsigned(axis);
    }
    branchSlabs.shrink_to_fit();
}

void Scene::clusterCompact() {
    if(compactNodes.empty()) return;
    std::vector<Small8> dst;
    dst.reserve(compactNodes.size());
    dst.push_back(compactNodes.front());
    auto append=[&](int parent,int lane) {
        int old=dst[parent].child[lane];
        int next=int(dst.size());
        dst.push_back(compactNodes[old]);
        dst[parent].child[lane]=next;
        return next;
    };
    auto emit=[&](auto&& self,int root)->void {
        int start=int(dst.size());
        for(int j=0;j<dst[root].count;++j)
            if(dst[root].child[j]>=0) append(root,j);
        int end=int(dst.size());
        for(int i=start;i<end;++i)
            for(int j=0;j<dst[i].count;++j)
                if(dst[i].child[j]>=0) self(self,append(i,j));
    };
    emit(emit,0);
    compactNodes.swap(dst);
}

void Scene::makeTiledNodes() {
    tiledNodes.clear();
    tiledNodes.resize(compactNodes.size());
    for(size_t i=0;i<compactNodes.size();i++) {
        auto& dst=tiledNodes[i]; const auto& src=compactNodes[i];
        dst.count=src.count;
        for(int j=0;j<src.count;j++) {
            dst.child[j]=src.child[j];
            for(int a=0;a<3;a++) {
                dst.block[j/4].lo[a][j%4]=src.lo[a][j];
                dst.block[j/4].hi[a][j%4]=src.hi[a][j];
            }
        }
    }
}
} // namespace rt
