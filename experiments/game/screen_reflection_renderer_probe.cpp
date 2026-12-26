// Screen-space reflection candidates versus actual CPU Scene/BVH rays.
// This is a bounded research probe, not a general renderer or AMD SSR.
#include "rt.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>
using namespace rt;
using Clock=std::chrono::steady_clock;
static double ms(Clock::time_point a,Clock::time_point b) {
    return std::chrono::duration<double,std::milli>(b-a).count();
}
static Primitive quad(Vec p,Vec u,Vec v) {
    Primitive q; q.shape=Shape::Quad; q.p=p; q.u=u; q.v=v; return q;
}
struct Pixel { int id=-1; double z=INFINITY; Vec p{}; };
struct Input { Scene scene; std::vector<double> colors; double extent=1; };
static Input makeScene(const std::string& mode) {
    Input in;
    in.scene.materials.push_back(Material{Kind::Diffuse,{.5,.5,.5}});
    // 45-degree reflected ray (x+, z+) for incident (0,0,1).
    const double slope=1+std::sqrt(2.);
    in.scene.primitives.push_back(quad({-.02,-1,1-.02*slope},{.04,0,.04*slope},{0,2,0}));
    in.colors.push_back(.05); // Mirror is never a valid reflected hit.
    if(mode=="hidden") {
        // A camera-visible blocker hides the nearest secondary-ray object.
        in.scene.primitives.push_back(quad({.15,-1,.5},{.1,0,0},{0,2,0})); in.colors.push_back(.2);
        in.scene.primitives.push_back(quad({.2,-1,1.05},{0,2,0},{0,0,.3})); in.colors.push_back(.8);
        in.scene.primitives.push_back(quad({.7,-1,1.8},{.2,0,0},{0,2,0})); in.colors.push_back(.4);
    } else if(mode=="visible") {
        in.scene.primitives.push_back(quad({.1,-1,1.2},{.2,0,0},{0,2,0})); in.colors.push_back(.8);
    } else if(mode=="offscreen") {
        in.extent=.5;
        in.scene.primitives.push_back(quad({.7,-1,1.8},{.2,0,0},{0,2,0})); in.colors.push_back(.8);
    } else if(mode!="empty") throw std::runtime_error("unknown case");
    in.scene.build();
    return in;
}
struct Candidate { int id=-1; };
struct Setup {
    static constexpr int width=512,height=128;
    std::vector<Pixel> screen;
    std::vector<Ray> reflections;
    double prepassMs=0,buildInputMs=0;
    Stats primaryStats;
};
static Setup setup(const Input& in) {
    Setup a; a.screen.resize(Setup::width*Setup::height);
    auto start=Clock::now();
    for(int y=0;y<Setup::height;++y) for(int x=0;x<Setup::width;++x) {
        const double px=((x+.5)/Setup::width*2-1)*in.extent;
        const double py=(y+.5)/Setup::height*2-1;
        Ray ray{{px,py,0},{0,0,1},1e-6,3}; Hit h;
        if(in.scene.intersect(ray,h,a.primaryStats)) a.screen[size_t(y)*Setup::width+x]={h.primitive,h.p.z,h.p};
    }
    a.prepassMs=ms(start,Clock::now()); start=Clock::now();
    const Vec incoming{0,0,1};
    const Vec normal=unit(Vec{-(1+std::sqrt(2.)),0,1});
    const Vec reflected=incoming-normal*(2*dot(incoming,normal));
    for(int y=0;y<Setup::height;++y) for(int x=0;x<Setup::width;++x) {
        const Pixel& p=a.screen[size_t(y)*Setup::width+x];
        if(p.id==0) a.reflections.push_back({p.p,reflected,1e-6,2.5});
    }
    a.buildInputMs=ms(start,Clock::now());
    if(a.reflections.empty()) throw std::runtime_error("no primary mirror hits");
    return a;
}
static Candidate screenCandidate(const Setup& a,const Input& in,const Ray& r,uint64_t& samples) {
    constexpr double step=.01,thickness=.012;
    for(int n=1;n<=250;++n) {
        const Vec p=r.o+r.d*(n*step);
        if(p.x < -in.extent || p.x >= in.extent || p.y < -1 || p.y >= 1 || p.z<0 || p.z>3) break;
        int x=int((p.x/in.extent+1)*.5*Setup::width);
        int y=int((p.y+1)*.5*Setup::height);
        if(x<0 || x>=Setup::width || y<0 || y>=Setup::height) break;
        ++samples;
        const Pixel& d=a.screen[size_t(y)*Setup::width+x];
        if(d.id>0 && std::abs(p.z-d.z)<thickness) return {d.id};
    }
    return {};
}
struct Run {
    std::vector<int> ids;
    double screenMs=0,validateMs=0,fallbackMs=0,totalMs=0;
    uint64_t samples=0,candidates=0,accepted=0,fallbacks=0,directTests=0,segments=0;
    Stats stats;
};
static Run run(const Input& in,const Setup& a,int mode) {
    const auto allStart=Clock::now();
    Run out; std::vector<Candidate> candidates(a.reflections.size());
    if(mode) {
        auto start=Clock::now();
        for(size_t i=0;i<a.reflections.size();++i) {
            candidates[i]=screenCandidate(a,in,a.reflections[i],out.samples);
            out.candidates+=candidates[i].id>=0;
        }
        out.screenMs=ms(start,Clock::now());
    }
    out.ids.resize(a.reflections.size(),-1);
    for(size_t i=0;i<a.reflections.size();++i) {
        const Ray& ray=a.reflections[i]; const int id=candidates[i].id;
        if(mode==1 && id>=0) { out.ids[i]=id; ++out.accepted; continue; }
        if(mode==2 && id>=0) {
            auto start=Clock::now();
            double t=ray.hi; Vec n; ++out.directTests;
            bool candidateHit=in.scene.primitives[size_t(id)].intersect(ray,t,n);
            bool earlier=false;
            if(candidateHit) {
                Ray before=ray; before.hi=std::nextafter(t,-INFINITY);
                if(before.hi>=before.lo) { Hit witness; ++out.segments; earlier=in.scene.intersect(before,witness,out.stats,false,true); }
            }
            out.validateMs+=ms(start,Clock::now());
            if(candidateHit && !earlier) { out.ids[i]=id; ++out.accepted; continue; }
        }
        auto start=Clock::now(); Hit h; ++out.fallbacks;
        if(in.scene.intersect(ray,h,out.stats)) out.ids[i]=h.primitive;
        out.fallbackMs+=ms(start,Clock::now());
    }
    out.totalMs=ms(allStart,Clock::now());
    return out;
}
static double value(const Input& in,int id) { return id<0 ? .02 : in.colors[size_t(id)]; }
int main() try {
    std::cout<<std::fixed<<std::setprecision(6);
    for(const std::string mode:{"visible","hidden","offscreen","empty"}) {
        auto build=Clock::now(); Input in=makeScene(mode); double buildMs=ms(build,Clock::now());
        Setup a=setup(in);
        for(int repeat=0;repeat<8;++repeat) {
            Run base,approx,verified;
            if(repeat%2) { verified=run(in,a,2); approx=run(in,a,1); base=run(in,a,0); }
            else { base=run(in,a,0); approx=run(in,a,1); verified=run(in,a,2); }
            uint64_t approxWrong=0,verifiedWrong=0,truthHits=0; double error=0;
            for(size_t i=0;i<base.ids.size();++i) {
                truthHits+=base.ids[i]>=0;
                approxWrong+=base.ids[i]!=approx.ids[i]; verifiedWrong+=base.ids[i]!=verified.ids[i];
                const double e=value(in,base.ids[i])-value(in,approx.ids[i]); error+=e*e;
            }
            if(verifiedWrong) throw std::runtime_error("validated path disagrees with full BVH");
            if(mode=="visible" && (!truthHits || approxWrong || !verified.accepted)) throw std::runtime_error("visible case not exercised");
            if(mode=="hidden" && (!truthHits || !approxWrong || !verified.fallbacks)) throw std::runtime_error("hidden case not exercised");
            if(mode=="offscreen" && (!truthHits || approx.candidates || approx.fallbacks!=a.reflections.size())) throw std::runtime_error("offscreen case not exercised");
            if(mode=="empty" && truthHits) throw std::runtime_error("empty case not exercised");
            auto report=[&](const char* name,const Run& r,uint64_t wrong,double mse) {
                std::cout<<"case="<<mode<<" repeat="<<repeat<<" mode="<<name<<" rays="<<a.reflections.size()
                  <<" candidates="<<r.candidates<<" accepted="<<r.accepted<<" fallback="<<r.fallbacks
                  <<" direct_tests="<<r.directTests<<" segment_queries="<<r.segments<<" box_tests="<<r.stats.boxTests
                  <<" primitive_tests="<<r.stats.primitiveTests<<" screen_samples="<<r.samples
                  <<" truth_hits="<<truthHits<<" wrong="<<wrong<<" mse="<<mse<<" screen_ms="<<r.screenMs<<" validate_ms="<<r.validateMs
                  <<" fallback_ms="<<r.fallbackMs<<" total_ms="<<r.totalMs
                  <<" bvh_build_ms="<<buildMs<<" gbuffer_ms="<<a.prepassMs<<" mirror_setup_ms="<<a.buildInputMs
                  <<" gbuffer_primitive_tests="<<a.primaryStats.primitiveTests<<'\n';
            };
            report("full",base,0,0); report("approx",approx,approxWrong,error/base.ids.size()); report("verified",verified,0,0);
        }
    }
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
