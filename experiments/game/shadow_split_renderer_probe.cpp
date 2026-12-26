#include "rt.hpp"
#include <algorithm>
#include <chrono>
#include <iostream>
#include <random>
#include <stdexcept>
#include <vector>
using namespace rt;
using Clock=std::chrono::steady_clock;
static double ms(Clock::time_point a,Clock::time_point b) { return std::chrono::duration<double,std::milli>(b-a).count(); }
static Primitive sphere(Vec p,double radius) { Primitive s; s.shape=Shape::Sphere; s.p=p; s.radius=radius; return s; }
static bool blocked(const Scene& s,const Ray& r,Stats& stats) { Hit h; return s.intersect(r,h,stats,false,true); }
struct Result { double build=0, cache=0, trace=0; uint64_t tests=0,queries=0; std::vector<unsigned char> values; };
static Result run(bool split,bool movingRays,const std::vector<Primitive>& fixed,const std::vector<Ray>& input) {
    Result r; Stats stats; Scene stationary; std::vector<unsigned char> cache(input.size());
    if(split) { auto a=Clock::now(); stationary.primitives=fixed; stationary.build(); r.build+=ms(a,Clock::now()); }
    for(int frame=0;frame<4;++frame) {
        std::vector<Ray> rays=input;
        if(movingRays) for(auto& ray:rays) ray.o.x+=frame*.013;
        Primitive moving=sphere({-.7+frame*.45,0,.7},.38);
        Scene scene; auto a=Clock::now();
        if(!split) scene.primitives=fixed;
        scene.primitives.push_back(moving); scene.build(); r.build+=ms(a,Clock::now());
        if(split && (frame==0 || movingRays)) {
            a=Clock::now();
            for(size_t i=0;i<rays.size();++i) cache[i]=blocked(stationary,rays[i],stats);
            r.cache+=ms(a,Clock::now());
        }
        a=Clock::now();
        for(size_t i=0;i<rays.size();++i) {
            bool value=split && cache[i];
            if(!value) { ++r.queries; value=blocked(scene,rays[i],stats); }
            r.values.push_back(value);
        }
        r.trace+=ms(a,Clock::now());
    }
    r.tests=stats.primitiveTests; return r;
}
int main() try {
    std::vector<Primitive> fixed;
    for(int y=0;y<8;++y) for(int x=0;x<8;++x) fixed.push_back(sphere({(x-3.5)*.45,(y-3.5)*.45,0},.13));
    std::mt19937_64 gen(54); std::uniform_real_distribution<double> u(-2,2);
    std::vector<Ray> rays; for(int i=0;i<4096;++i) rays.push_back({{u(gen),u(gen),-2},{0,0,4},1e-6,1.-1e-6});
    for(bool moving:{false,true}) for(int repeat=0;repeat<8;++repeat) {
        Result baseline,split;
        if(repeat%2) { split=run(true,moving,fixed,rays); baseline=run(false,moving,fixed,rays); }
        else { baseline=run(false,moving,fixed,rays); split=run(true,moving,fixed,rays); }
        if(baseline.values!=split.values) throw std::runtime_error("visibility mismatch");
        std::cout<<"moving="<<moving<<" repeat="<<repeat<<" mismatch=0"
          <<" base_build="<<baseline.build<<" base_trace="<<baseline.trace
          <<" base_total="<<baseline.build+baseline.trace<<" base_queries="<<baseline.queries<<" base_tests="<<baseline.tests
          <<" split_build="<<split.build<<" split_cache="<<split.cache<<" split_trace="<<split.trace
          <<" split_total="<<split.build+split.cache+split.trace<<" split_dynamic_queries="<<split.queries<<" split_tests="<<split.tests<<'\n';
    }
    // Explicitly rebuild static cache after a geometry edit.
    Scene changed; changed.primitives.push_back(sphere({0,0,0},.9)); changed.build();
    std::vector<unsigned char> cache; Stats stats;
    for(const auto& ray:rays) cache.push_back(blocked(changed,ray,stats));
    for(size_t i=0;i<rays.size();++i) if(bool(cache[i])!=blocked(changed,rays[i],stats)) throw std::runtime_error("static edit mismatch");
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
