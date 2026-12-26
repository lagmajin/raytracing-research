#include "rt.hpp"

#include <cstring>
#include <iostream>
#include <random>
#include <stdexcept>

using namespace rt;

namespace {
void require(bool value,const char* why) {
    if(!value) throw std::runtime_error(why);
}

bool same(Vec a,Vec b) {
    return a.x==b.x && a.y==b.y && a.z==b.z;
}

void compareTrees(const Scene& reference,const Scene& updated) {
    require(reference.order==updated.order,"primitive order changed");
    require(reference.nodes.size()==updated.nodes.size(),"binary node count");
    for(size_t i=0;i<updated.nodes.size();++i) {
        const auto& a=reference.nodes[i];
        const auto& b=updated.nodes[i];
        require(a.left==b.left && a.right==b.right && a.begin==b.begin && a.end==b.end &&
                same(a.box.lo,b.box.lo) && same(a.box.hi,b.box.hi),"binary tree changed");
    }
    require(reference.compactNodes.size()==updated.compactNodes.size(),"compact node count");
    for(size_t i=0;i<updated.compactNodes.size();++i) {
        const auto& a=reference.compactNodes[i];
        const auto& b=updated.compactNodes[i];
        require(a.count==b.count && !std::memcmp(a.child,b.child,sizeof(a.child)) &&
                !std::memcmp(a.lo,b.lo,sizeof(a.lo)) && !std::memcmp(a.hi,b.hi,sizeof(a.hi)),
                "compact order, references or directed endpoints differ");
    }
    require(reference.bvhStats.maxLeaf==updated.bvhStats.maxLeaf &&
            reference.bvhStats.leaves==updated.bvhStats.leaves &&
            reference.bvhStats.packStack==updated.bvhStats.packStack &&
            reference.bvhStats.packFallback==updated.bvhStats.packFallback &&
            reference.intervalBounds==updated.intervalBounds,"structural metadata differs");
    require(updated.bvhStats.binCandidates<=reference.bvhStats.binCandidates,"extra bin tests");
    require(updated.bvhStats.packTransitions<=reference.bvhStats.packTransitions,"extra DP candidates");
}

void options() {
    Scene s;
    s.primitives.push_back({Shape::Sphere,0,{},{},{},1});
    for(int mode=0;mode<4;++mode) {
        s.bvhBuild.sparseBins=mode==0;
        s.bvhBuild.streamPack=mode!=0;
        s.eight=mode!=1;
        s.compact=mode==2;
        s.bvhBuild.packCost=mode==3 ? 0 : -1;
        bool rejected=false;
        try { s.build(); } catch(const std::invalid_argument&) { rejected=true; }
        require(rejected,"invalid builder silently accepted");
    }
    s.bvhBuild={};
    s.compact=s.eight=s.sah=true;
    s.bvhBuild.sparseBins=s.bvhBuild.streamPack=true;
    s.bvhBuild.packCost=0;
    s.bvhBuild.leafSize=1;
    s.primitives.push_back({Shape::Sphere,0,{0,1,0},{},{},1});
    s.build();
    require(s.bvhStats.pairCuts==1 && s.bvhStats.binCandidates==1 &&
            s.bvhStats.packTransitions==1,"two-leaf fast path not taken");
    s.primitives[1].p={};
    s.build();
    require(!s.bvhStats.pairCuts && !s.bvhStats.binCandidates,"empty axis should fall back");
    s.primitives.clear();
    s.build();
    require(!s.bvhStats.packPlanBytes && s.compactNodes.empty(),"stale streaming build");
}

Scene makeScene(int n,int pattern) {
    Scene s;
    std::mt19937 gen(107+n);
    std::uniform_real_distribution<double> pos(-8,8);
    for(int i=0;i<n;++i) {
        Vec p{pos(gen),pos(gen),pos(gen)};
        if(pattern==1) p={double(i%4),double(i%7),double(i%2)};
        if(pattern==2) p={0,-0.,0}; // all axes have zero extent
        if(pattern==3) p={double((i*17)%33),double(i%2),0}; // many exact bin boundaries
        if(pattern==4) p={1.e8+.03*i,-1.e8+.06*(i%5),pos(gen)*1.e-17};
        if(pattern==5) p={std::ldexp(1.,i%64),0,0}; // force deep SAH fallback
        if(i%5 || pattern==2 || pattern==5)
            s.primitives.push_back({Shape::Sphere,0,p,{},{},.1+.03*(i%3)});
        else s.primitives.push_back({i%2 ? Shape::Triangle : Shape::Quad,0,p,{.2,.12,0},{.2,.2,.01}});
    }
    return s;
}
} // namespace

int main() try {
    options();
    size_t comparisons=0;
    for(int n:{1,2,3,7,8,9,17,37,67,149,513}) for(int pattern=0;pattern<6;++pattern) {
        auto ref=makeScene(n,pattern);
        Scene actual=ref;
        for(int bins:{4,8,16,32}) for(int leaf:{1,2,4,8}) for(int mode=0;mode<6;++mode) {
            ref.sah=actual.sah=true;
            ref.sahBins=actual.sahBins=bins;
            ref.compact=actual.compact=ref.eight=actual.eight=mode>=2;
            ref.inlineLeaves=actual.inlineLeaves=false;
            auto& opt=ref.bvhBuild;
            opt.leafSize=leaf;
            opt.cacheGeometry=mode%2;
            opt.longestAxis=mode==1 || mode==3;
            opt.sweepLimit=mode==4 ? 8 : 0;
            opt.traversalCost=mode==5 ? .6 : 0;
            opt.packCost=ref.eight ? (mode-2)*.5 : -1;
            actual.bvhBuild=opt;
            actual.bvhBuild.sparseBins=true;
            actual.bvhBuild.streamPack=ref.eight;
            ref.build(); actual.build();
            compareTrees(ref,actual);
            if(ref.eight) {
                require(actual.bvhStats.packPlanBytes<ref.bvhStats.packPlanBytes,"plan storage not reduced");
                require(ref.bvhStats.packTransitions==28ull*(ref.bvhStats.leaves-1),"reference cost count");
            }
            ++comparisons;
        }
    }
    std::cout<<"paired trees="<<comparisons<<"\n";
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<"\n"; return 1;
}
