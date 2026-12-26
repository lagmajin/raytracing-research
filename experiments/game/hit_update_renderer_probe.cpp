// Scene/BVH test of one-frame hit-priority lag; not a BLAS benchmark.
#include "rt.hpp"
#include <chrono>
#include <iostream>
#include <stdexcept>
#include <vector>
using namespace rt;
using Clock=std::chrono::steady_clock;
static Primitive sphere(Vec p) { Primitive x; x.shape=Shape::Sphere; x.p=p; x.radius=.35; return x; }
static int trace(const Scene& s,const Ray& r,Stats& stats) { Hit h; return s.intersect(r,h,stats)?h.primitive:-1; }
int main() try {
    // Object 1 is hidden off screen for two frames then moves directly in front.
    const std::vector<std::vector<Vec>> frames={{{-.6,0,0},{5,0,0}},{{-.6,0,0},{4,0,0}},{{-.6,0,0},{0,0,-.5}},{{-.6,0,0},{0,0,-.5}}};
    std::vector<Ray> rays; for(int i=0;i<101;++i) rays.push_back({{(i-50)*.02,0,-2},{0,0,1},1e-6,4});
    std::vector<Vec> cached=frames[0]; int previousHits[2]={0,0};
    for(size_t f=0;f<frames.size();++f) {
        auto begin=Clock::now(); Scene exact; for(auto p:frames[f]) exact.primitives.push_back(sphere(p)); exact.build();
        auto exactBuilt=Clock::now(); Stats baselineStats; std::vector<int> truth;
        for(const auto& ray:rays) truth.push_back(trace(exact,ray,baselineStats));
        auto exactDone=Clock::now();
        // Fixed budget of one; ties resolve to lower index. Frame 0 fully initialized.
        int selected=previousHits[1]>previousHits[0]?1:0;
        int updates=0;
        if(f>0) { auto p=frames[f][selected]; if(cached[selected].x!=p.x || cached[selected].y!=p.y || cached[selected].z!=p.z) ++updates; cached[selected]=p; }
        Scene stale; for(auto p:cached) stale.primitives.push_back(sphere(p)); auto staleBuildStart=Clock::now(); stale.build(); auto staleBuilt=Clock::now();
        int mismatches=0; int hits[2]={0,0}; Stats staleStats;
        for(size_t i=0;i<rays.size();++i) { int id=trace(stale,rays[i],staleStats); if(id>=0) ++hits[id]; if(id!=truth[i]) ++mismatches; }
        auto staleDone=Clock::now();
        // Exact fallback updates every changed primitive, irrespective of hit history.
        int fallbackUpdates=0;
        for(size_t i=0;i<cached.size();++i) if(cached[i].x!=frames[f][i].x || cached[i].y!=frames[f][i].y || cached[i].z!=frames[f][i].z) ++fallbackUpdates;
        Scene fallback; for(auto p:frames[f]) fallback.primitives.push_back(sphere(p)); fallback.build(); Stats fallbackStats;
        for(size_t i=0;i<rays.size();++i) if(trace(fallback,rays[i],fallbackStats)!=truth[i]) throw std::runtime_error("fallback mismatch");
        if(f==2 && (previousHits[1]!=0 || mismatches==0 || fallbackUpdates==0)) throw std::runtime_error("expected unseen-object counterexample missing");
        previousHits[0]=hits[0]; previousHits[1]=hits[1];
        auto ms=[](auto a,auto b){return std::chrono::duration<double,std::milli>(b-a).count();};
        std::cout<<"frame="<<f<<" mismatches="<<mismatches<<" fallback_mismatches=0 selected="<<selected
                 <<" priority_updates="<<updates<<" fallback_extra_updates="<<fallbackUpdates<<" hits="<<hits[0]<<","<<hits[1]
                 <<" baseline_build_ms="<<ms(begin,exactBuilt)<<" baseline_trace_ms="<<ms(exactBuilt,exactDone)
                 <<" priority_build_ms="<<ms(staleBuildStart,staleBuilt)<<" priority_trace_ms="<<ms(staleBuilt,staleDone)<<'\n';
    }
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
