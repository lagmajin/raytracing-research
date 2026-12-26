// Exact direct-segment visibility in a restricted two-room CPU Scene/BVH.
// No claim is made for general 3D portal/PVS geometry or transparent transport.
#include "rt.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <limits>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

using namespace rt;
using Clock=std::chrono::steady_clock;
static double millis(Clock::time_point a,Clock::time_point b) {
    return std::chrono::duration<double,std::milli>(b-a).count();
}
struct Door { double yl,yh,zl,zh; uint64_t generation; };
static void face(Scene& s,Vec p,Vec u,Vec v) {
    Primitive q{}; q.shape=Shape::Quad; q.p=p; q.u=u; q.v=v; s.primitives.push_back(q);
}
static Scene makeScene(const Door& d) {
    Scene s;
    // A closed 4x4x4 box, partitioned by x=0 with one rectangular opening.
    face(s,{-2,-2,-2},{0,4,0},{0,0,4}); face(s,{2,-2,-2},{0,4,0},{0,0,4});
    face(s,{-2,-2,-2},{4,0,0},{0,0,4}); face(s,{-2,2,-2},{4,0,0},{0,0,4});
    face(s,{-2,-2,-2},{4,0,0},{0,4,0}); face(s,{-2,-2,2},{4,0,0},{0,4,0});
    face(s,{0,-2,-2},{0,d.yl+2,0},{0,0,4});
    face(s,{0,d.yh,-2},{0,2-d.yh,0},{0,0,4});
    face(s,{0,d.yl,-2},{0,d.yh-d.yl,0},{0,0,d.zl+2});
    face(s,{0,d.yl,d.zh},{0,d.yh-d.yl,0},{0,0,2-d.zh});
    s.build(); return s;
}
struct Group { std::vector<size_t> indices; bool reject=false; };
struct Certificate { uint64_t sceneGeneration=0,rayGeneration=0; std::vector<Group> groups; };
static constexpr int W=128,H=128,TILE=8;
static constexpr double EPS=1e-6;
static std::vector<Ray> rays(double shift) {
    std::vector<Ray> r; r.reserve(W*H);
    for(int y=0;y<H;++y) for(int x=0;x<W;++x) {
        const double py=-1.8+3.6*(y+.5)/H+shift,pz=-1.8+3.6*(x+.5)/W;
        // The y coordinate changes slightly along each segment.
        r.push_back({{-1,py,pz},{2,.08*std::sin(pz),0},EPS,1.-EPS});
    }
    return r;
}
static Certificate buildCertificate(const Door& d,uint64_t rayGeneration,const std::vector<Ray>& rs) {
    Certificate c; c.sceneGeneration=d.generation; c.rayGeneration=rayGeneration;
    for(int gy=0;gy<H;gy+=TILE) for(int gx=0;gx<W;gx+=TILE) {
        Group g;
        double yl=INFINITY,yh=-INFINITY,zl=INFINITY,zh=-INFINITY;
        bool eligible=true;
        for(int y=gy;y<gy+TILE;++y) for(int x=gx;x<gx+TILE;++x) {
            size_t i=size_t(y)*W+x; g.indices.push_back(i);
            const Ray& r=rs[i]; Vec a=r.o+r.d*r.lo,b=r.o+r.d*r.hi;
            if(!(std::isfinite(r.lo) && std::isfinite(r.hi) && r.lo<r.hi &&
                 std::isfinite(a.x) && std::isfinite(a.y) && std::isfinite(a.z) &&
                 std::isfinite(b.x) && std::isfinite(b.y) && std::isfinite(b.z) &&
                 a.x<-EPS && b.x>EPS)) eligible=false;
            yl=std::min({yl,a.y,b.y}); yh=std::max({yh,a.y,b.y});
            zl=std::min({zl,a.z,b.z}); zh=std::max({zh,a.z,b.z});
        }
        // This strict interior guard and epsilon are heuristic FP margins,
        // not a bound for arbitrary scene scales or arithmetic.
        bool within=yl>-2+EPS && yh<2-EPS && zl>-2+EPS && zh<2-EPS;
        bool outside=yh<d.yl-EPS || yl>d.yh+EPS || zh<d.zl-EPS || zl>d.zh+EPS;
        g.reject=eligible && within && outside; c.groups.push_back(std::move(g));
    }
    return c;
}
struct Result { std::vector<unsigned char> pixels; uint64_t skipped=0,queries=0,primitives=0; double time=0; };
static Result run(const Scene& s,const std::vector<Ray>& rs,const Certificate& c,uint64_t sceneGeneration,
                  uint64_t rayGeneration,bool useCertificate,bool direct,bool opaque) {
    Result out; out.pixels.resize(rs.size()); Stats stats;
    auto start=Clock::now();
    const bool valid=useCertificate && direct && opaque && c.sceneGeneration==sceneGeneration && c.rayGeneration==rayGeneration;
    if(!useCertificate) {
        // The baseline neither builds nor traverses certificate/tile storage.
        for(size_t i=0;i<rs.size();++i) {
            Hit hit; out.pixels[i]=!s.intersect(rs[i],hit,stats,false,true); ++out.queries;
        }
    } else {
        for(const Group& g:c.groups) {
            const bool skip=valid && g.reject;
            for(size_t i:g.indices) {
                if(skip) { out.pixels[i]=0; ++out.skipped; }
                else { Hit hit; out.pixels[i]=!s.intersect(rs[i],hit,stats,false,true); ++out.queries; }
            }
        }
    }
    out.time=millis(start,Clock::now()); out.primitives=stats.primitiveTests; return out;
}
static void ensureEqual(const Result& ref,const Result& test,const char* label) {
    if(ref.pixels!=test.pixels) throw std::runtime_error(std::string(label)+" visibility mismatch");
}
static size_t differences(const Result& a,const Result& b) {
    size_t count=0; for(size_t i=0;i<a.pixels.size();++i) count+=a.pixels[i]!=b.pixels[i]; return count;
}
static void save(const char* path,const Result& r) {
    std::vector<Vec> img(r.pixels.size());
    for(size_t i=0;i<img.size();++i) img[i]=Vec{double(r.pixels[i]),double(r.pixels[i]),double(r.pixels[i])};
    writePfm(path,W,H,img);
}
int main(int argc,char** argv) try {
    Door first{-.5,.5,-.5,.5,1},second{.8,1.6,-.5,.5,2};
    auto input=rays(0); auto begin=Clock::now(); Scene scene=makeScene(first);
    double buildMs=millis(begin,Clock::now()); begin=Clock::now();
    Certificate cert=buildCertificate(first,1,input); double certMs=millis(begin,Clock::now());
    size_t certificateBytes=sizeof(Certificate)+cert.groups.capacity()*sizeof(Group);
    for(const Group& g:cert.groups) certificateBytes+=g.indices.capacity()*sizeof(size_t);
    for(int repeat=0;repeat<8;++repeat) {
        Result base,fast;
        if(repeat%2) { fast=run(scene,input,cert,1,1,true,true,true); base=run(scene,input,cert,1,1,false,true,true); }
        else { base=run(scene,input,cert,1,1,false,true,true); fast=run(scene,input,cert,1,1,true,true,true); }
        ensureEqual(base,fast,"static");
        if(repeat==0 && argc==3) { save(argv[1],base); save(argv[2],fast); }
        std::cout<<"static repeat="<<repeat<<" baseline_ms="<<base.time<<" cached_ms="<<fast.time
                 <<" bvh_build_ms="<<buildMs<<" certificate_build_ms="<<certMs
                 <<" certificate_bytes_lower_bound="<<certificateBytes
                 <<" total="<<base.queries<<" skipped="<<fast.skipped<<" fallback="<<fast.queries
                 <<" base_primitives="<<base.primitives<<" fast_primitives="<<fast.primitives<<" mismatch=0\n";
    }
    Result base=run(scene,input,cert,1,1,false,true,true);
    Result trans=run(scene,input,cert,1,1,true,true,false),reflect=run(scene,input,cert,1,1,true,false,true);
    ensureEqual(base,trans,"transparent fallback"); ensureEqual(base,reflect,"reflection fallback");
    if(trans.skipped || reflect.skipped) throw std::runtime_error("unsafe transparency/reflection certificate");
    // Door edit: stale certificate cannot skip, but a rebuilt one can.
    begin=Clock::now(); Scene changed=makeScene(second); double changedBuild=millis(begin,Clock::now());
    Result changedBase=run(changed,input,cert,2,1,false,true,true);
    Result stale=run(changed,input,cert,2,1,true,true,true); ensureEqual(changedBase,stale,"door edit");
    if(stale.skipped) throw std::runtime_error("stale scene certificate used");
    // Deliberately lie about the generation to show why the guard matters.
    Result forcedStale=run(changed,input,cert,1,1,true,true,true);
    size_t staleDoorErrors=differences(changedBase,forcedStale);
    if(!staleDoorErrors) throw std::runtime_error("missing stale-door counterexample");
    begin=Clock::now(); auto rebuilt=buildCertificate(second,1,input); double rebuildMs=millis(begin,Clock::now());
    Result updated=run(changed,input,rebuilt,2,1,true,true,true); ensureEqual(changedBase,updated,"rebuilt door");
    auto shifted=rays(.15); Result movedBase=run(changed,shifted,rebuilt,2,2,false,true,true);
    Result moved=run(changed,shifted,rebuilt,2,2,true,true,true); ensureEqual(movedBase,moved,"changed ray endpoints");
    if(moved.skipped) throw std::runtime_error("stale ray certificate used");
    Result forcedMoved=run(changed,shifted,rebuilt,2,1,true,true,true);
    size_t staleRayErrors=differences(movedBase,forcedMoved);
    if(!staleRayErrors) throw std::runtime_error("missing stale-ray counterexample");
    std::cout<<"fallback_transparent="<<trans.queries<<" fallback_reflection="<<reflect.queries
             <<" door_stale_fallback="<<stale.queries<<" door_rebuilt_skip="<<updated.skipped
             <<" changed_ray_fallback="<<moved.queries<<" forced_stale_door_errors="<<staleDoorErrors
             <<" forced_stale_ray_errors="<<staleRayErrors<<" changed_bvh_build_ms="<<changedBuild
             <<" door_certificate_build_ms="<<rebuildMs<<" mismatch=0\n";
    // Boundary and near-boundary rays must not be certified by an individual group.
    std::vector<Ray> boundary(W*H,Ray{{-1,.5,-.4},{2,0,0},EPS,1.-EPS});
    auto edge=buildCertificate(first,3,boundary);
    for(const auto& g:edge.groups) if(g.reject) throw std::runtime_error("door boundary certified");
    auto edgeBase=run(scene,boundary,edge,1,3,false,true,true);
    auto edgeFast=run(scene,boundary,edge,1,3,true,true,true); ensureEqual(edgeBase,edgeFast,"boundary");
    std::cout<<"boundary_fallback="<<edgeFast.queries<<" mismatch=0\n";
    std::vector<Ray> invalid(W*H,Ray{{-1,1,1},{2,0,0},EPS,1.-EPS});
    invalid[0].o.y=std::numeric_limits<double>::quiet_NaN(); invalid[TILE].lo=1; invalid[TILE].hi=0;
    auto invalidCert=buildCertificate(first,4,invalid);
    if(invalidCert.groups[0].reject || invalidCert.groups[1].reject) throw std::runtime_error("invalid input certified");
    std::cout<<"invalid_input_groups_fallback=2\n";
    // Independent random cell/segment configurations exercise non-parallel
    // rays and door positions against the real BVH; finite tests prove no
    // general floating-point guarantee.
    uint64_t randomSkipped=0;
    for(int seed=0;seed<10;++seed) {
        std::mt19937_64 rng(5500+seed); std::uniform_real_distribution<double> center(-1.65,1.65), jitter(-.04,.04), shift(-.65,.65);
        Door door{shift(rng)-.4,0,shift(rng)-.4,0,uint64_t(seed+10)};
        door.yh=door.yl+.8; door.zh=door.zl+.8;
        Scene randomScene=makeScene(door); std::vector<Ray> randomRays(W*H);
        for(int gy=0;gy<H;gy+=TILE) for(int gx=0;gx<W;gx+=TILE) {
            double cy=center(rng),cz=center(rng);
            for(int y=gy;y<gy+TILE;++y) for(int x=gx;x<gx+TILE;++x) {
                Vec a{-1,cy+jitter(rng),cz+jitter(rng)},b{1,cy+jitter(rng),cz+jitter(rng)};
                randomRays[size_t(y)*W+x]={a,b-a,EPS,1.-EPS};
            }
        }
        auto randomCert=buildCertificate(door,1,randomRays);
        auto exact=run(randomScene,randomRays,randomCert,door.generation,1,false,true,true);
        auto tested=run(randomScene,randomRays,randomCert,door.generation,1,true,true,true);
        ensureEqual(exact,tested,"random groups"); randomSkipped+=tested.skipped;
    }
    std::cout<<"random_cases="<<10*W*H<<" skipped="<<randomSkipped<<" mismatch=0\n";
} catch(const std::exception& e) { std::cerr<<"portal_pvs_scene_probe: "<<e.what()<<'\n'; return 1; }
