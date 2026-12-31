#include "rt.hpp"
#include <cassert>
#include <cstdlib>
#include <numeric>
#include <random>
#include <iostream>

int main() {
    rt::Scene s;
    std::mt19937 rng(772);
    for(int i=0;i<140000;++i)
        s.primitives.push_back({rt::Shape::Triangle,0,
            {double(rng()%197),double(rng()%53),double(rng()%11)}, {1,0,0},{0,1,0}});
    auto build=[&](bool parallel) {
#ifdef _WIN32
        _putenv_s("RT_MAIN_PARALLEL",parallel?"1":"");
#else
        if(parallel) setenv("RT_MAIN_PARALLEL","1",1);
        else unsetenv("RT_MAIN_PARALLEL");
#endif
        s.nodes.clear();
        s.order.resize(s.primitives.size());
        std::iota(s.order.begin(),s.order.end(),0);
        int root=s.buildNode(0,int(s.order.size()));
        assert(root==0);
    };
    for(int variant=0;variant<3;++variant) {
        s.sah=variant!=0;
        s.bvhBuild.sparseBins=variant==2;
        s.bvhBuild.sweepLimit=variant==2?16:0;
        build(false);
        auto nodes=s.nodes;
        auto order=s.order;
        auto stats=s.bvhStats;
        build(true);
        assert(s.nodes.size()==nodes.size() && s.order==order);
        assert(s.bvhStats.leaves==stats.leaves && s.bvhStats.binCandidates==stats.binCandidates);
        for(size_t j=0;j<nodes.size();++j) {
            auto& x=nodes[j];auto& y=s.nodes[j];
            assert(x.left==y.left && x.right==y.right && x.begin==y.begin && x.end==y.end);
            for(int k=0;k<3;++k)
                assert(x.box.lo[k]==y.box.lo[k] && x.box.hi[k]==y.box.hi[k]);
        }
        std::cout<<variant<<" matched "<<nodes.size()<<" nodes\n";
    }
}
