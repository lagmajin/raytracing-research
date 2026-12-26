#include "rt.hpp"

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

// Cost[k] for k >= 2 excludes the current node, and is the minimum cost
// of exposing k children to a wide parent. Cost[1] materializes a node
// (or a direct reference for a leaf). Primitive costs do not depend on
// the grouping of an already built binary tree.
struct Plan {
    double cost[9];
    unsigned char left[9]{},best=1;
    Plan() { std::fill_n(cost,9,INFINITY); }
};

struct WideBuilder {
    Scene& scene;
    std::vector<Plan> plans;

    explicit WideBuilder(Scene& s) : scene(s),plans(s.nodes.size()) {
        // The temporary geometry/sweep buffers no longer exist here.
        s.bvhStats.scratchBytes=std::max(s.bvhStats.scratchBytes,
            uint64_t(plans.capacity()*sizeof(Plan)));
    }

    bool plan() {
        // All children follow their parents in the binary tree.
        for(int id=int(plans.size())-1;id>=0;--id) {
            const auto& n=scene.nodes[id];
            auto& p=plans[id];
            if(n.left<0) { p.cost[1]=0; continue; }
            const auto& l=plans[n.left];
            const auto& r=plans[n.right];
            auto d=n.box.hi-n.box.lo;
            const double area=d.x*d.y+d.y*d.z+d.z*d.x;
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

    int write(int root,int& capacity) {
        int index=int(scene.packed.size());
        scene.packed.emplace_back();
        Node8 dst;
        int maxChild=1;
        auto emit=[&](auto&& self,int id,int k)->void {
            const auto& n=scene.nodes[id];
            if(k>1) {
                int left=plans[id].left[k];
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
        scene.packed[index]=dst;
        return index;
    }
};
} // namespace

void Scene::packByArea() {
    WideBuilder builder(*this);
    if(builder.plan()) {
        builder.write(0,bvhStats.packStack);
        if(bvhStats.packStack<=stack8Capacity) return;
        packed.clear();
    }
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
