// Direct-light Cornell image probe for exact static/dynamic shadow splitting.
// This independent integrator uses the renderer's camera, Scene and BVH.
#include "rt.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>
using namespace rt;
using Clock=std::chrono::steady_clock;
constexpr int SPP=4, FRAMES=4;
struct Entry { Ray ray; unsigned generation=~0u; bool valid=false,blocked=false; };
struct Result {
    std::vector<Vec> image;
    uint64_t shadows=0,staticQueries=0,dynamicQueries=0,reused=0,staticBlocked=0,boxTests=0,primitiveTests=0;
    double initMs=0,buildMs=0,renderMs=0;
    size_t bytes=0,peakBvhBytes=0;
};
static double elapsed(Clock::time_point a) { return std::chrono::duration<double,std::milli>(Clock::now()-a).count(); }
static bool same(const Ray& a,const Ray& b) {
    return a.o.x==b.o.x && a.o.y==b.o.y && a.o.z==b.o.z &&
           a.d.x==b.d.x && a.d.y==b.d.y && a.d.z==b.d.z && a.lo==b.lo && a.hi==b.hi;
}
static bool blocked(const Scene& s,const Ray& r,Stats& st) { Hit h; return s.intersect(r,h,st,false,true); }
static Vec offset(Vec p,Vec n,Vec d) {
    double scale=1e-5*std::max({1.,std::abs(p.x),std::abs(p.y),std::abs(p.z)});
    return p+n*(dot(n,d)>=0?scale:-scale);
}
// fixed: identical random inputs; independent: new randoms; camera: translated
// camera; edit: static object changes; light: emitter moves; alpha: opacity edit.
static Result run(const Scene& source,const std::string& scenario,int seed,int mode) {
    auto init=Clock::now();
    Result out;
    const size_t pixels=size_t(source.width)*source.height;
    std::vector<Entry> cache(mode>=2?pixels*SPP:0);
    out.bytes=cache.size()*sizeof(Entry);
    out.image.reserve(pixels*FRAMES);
    out.initMs=elapsed(init);
    Scene statics;
    unsigned generation=0;
    for(int frame=0;frame<FRAMES;++frame) {
        auto t=Clock::now();
        Scene base=source;
        if(scenario=="edit" && frame>=2) { base.primitives[6].p.x+=.25; generation=1; }
        if(scenario=="camera") { base.eye.x+=.035*frame; base.target.x+=.035*frame; }
        if(scenario=="light") { base.primitives[5].p.x+=.08*frame; generation=unsigned(frame); }
        if(scenario=="alpha") {
            Primitive card{Shape::Quad,0,{-.75,1.5,-.75},{1.5,0,0},{0,0,1.5},0};
            base.primitives.push_back(card);
            base.opacityWidth=2; base.opacityHeight=2;
            base.opacityPixels.assign(4,frame<2?1.f:0.f);
            generation=unsigned(frame>=2);
        }
        const bool rebuildStatic=mode && (frame==0 || ((scenario=="edit" || scenario=="alpha") && frame==2) || scenario=="light");
        if(rebuildStatic) { statics=base; statics.build(); }
        Primitive moving{Shape::Sphere,0,{-.45+.3*frame,1.25,.15},{},{},.2};
        Scene dynamic;
        if(mode) { dynamic.materials=base.materials; dynamic.primitives.push_back(moving); dynamic.build(); }
        Scene combined=base; combined.primitives.push_back(moving); combined.build();
        auto bvhBytes=[](const Scene& s) { return s.nodes.capacity()*sizeof(Node)+s.order.capacity()*sizeof(int); };
        out.peakBvhBytes=std::max(out.peakBvhBytes,bvhBytes(combined)+(mode?bvhBytes(statics)+bvhBytes(dynamic):0));
        out.buildMs+=elapsed(t);
        Stats stats;
        t=Clock::now();
        const int lightId=combined.lights.at(0);
        const Primitive& light=combined.primitives[lightId];
        const Vec lightNormal=unit(cross(light.u,light.v));
        for(size_t i=0;i<pixels;++i) {
            Vec sum{};
            for(int k=0;k<SPP;++k) {
                const uint64_t key=uint64_t(seed) ^ ((i*SPP+k+1)*0xd2b74407b1ce6e93ULL)
                    ^ (scenario=="independent" ? uint64_t(frame)*0xa0761d6478bd642fULL : 0);
                Rng rng(key);
                const double u=rng.uniform(),v=rng.uniform();
                Ray primary=cameraRay(combined,double(i%source.width)+u,double(i/source.width)+v);
                Hit h;
                if(!combined.intersect(primary,h,stats)) continue;
                const Material& mat=combined.materials[combined.primitives[h.primitive].material];
                if(mat.kind==Kind::Light) { sum=sum+mat.color; continue; }
                if(mat.kind!=Kind::Diffuse) continue;
                Vec n=dot(primary.d,h.n)<0?h.n:-h.n;
                const double r1=rng.uniform(),r2=rng.uniform();
                Vec lp=light.sampleArea(r1,r2),to=lp-h.p;
                double d2=dot(to,to); if(!(d2>0)) continue;
                Vec wi=to/std::sqrt(d2);
                double cs=std::max(0.,dot(n,wi)),cl=std::max(0.,dot(lightNormal,-wi));
                if(!(cs>0 && cl>0)) continue;
                Vec origin=offset(h.p,h.n,wi),segment=lp-origin;
                double distance=length(segment); if(distance<=2e-5) continue;
                Ray shadow{origin,segment/distance,1e-6,distance-2e-5};
                ++out.shadows;
                bool occluded=false;
                if(!mode) occluded=blocked(combined,shadow,stats);
                else {
                    Entry* entry=mode>=2?&cache[i*SPP+k]:nullptr;
                    bool staticHit;
                    if(entry && entry->valid && (mode==3 || entry->generation==generation) && same(entry->ray,shadow)) {
                        ++out.reused; staticHit=entry->blocked;
                    } else {
                        ++out.staticQueries; staticHit=blocked(statics,shadow,stats);
                        if(entry) *entry={shadow,generation,true,staticHit};
                    }
                    if(staticHit) { occluded=true; ++out.staticBlocked; }
                    else { ++out.dynamicQueries; occluded=blocked(dynamic,shadow,stats); }
                }
                if(!occluded) sum=sum+mat.color*combined.materials[light.material].color*(cs*cl*light.area()/(pi*d2));
            }
            out.image.push_back(sum/SPP);
        }
        out.renderMs+=elapsed(t); out.boxTests+=stats.boxTests; out.primitiveTests+=stats.primitiveTests;
    }
    return out;
}
int main(int argc,char** argv) try {
    Scene base; base.load(argc>1?argv[1]:"scenes/cornell.rt");
    if(base.primitives.size()<8 || base.lights.size()!=1 || !base.opacityPixels.empty())
        throw std::runtime_error("probe requires the ordinary one-light Cornell scene");
    std::cout<<"scenario,seed,mode,init_ms,build_ms,render_ms,total_ms,shadows,static_queries,dynamic_queries,reused,static_blocked,box_tests,primitive_tests,cache_bytes,peak_bvh_bytes,mismatch\n";
    for(const std::string scenario:{"fixed","independent","camera","edit","light","alpha"}) for(int seed:{301,307,311,313,317}) {
        Result rows[3];
        // Reverse order every other seed to avoid a permanent first-run bias.
        for(int j=0;j<3;++j) { int mode=seed%4==1?j:2-j; rows[mode]=run(base,scenario,seed,mode); }
        for(int m=0;m<3;++m) {
            uint64_t mismatch=0;
            for(size_t i=0;i<rows[0].image.size();++i)
                if(std::memcmp(&rows[0].image[i],&rows[m].image[i],sizeof(Vec))) ++mismatch;
            if(mismatch) throw std::runtime_error("output mismatch");
            const Result& r=rows[m];
            std::cout<<scenario<<','<<seed<<','<<(m==0?"combined":m==1?"split":"split-cache")<<','
              <<r.initMs<<','<<r.buildMs<<','<<r.renderMs<<','<<r.initMs+r.buildMs+r.renderMs<<','<<r.shadows<<','<<r.staticQueries<<','
              <<r.dynamicQueries<<','<<r.reused<<','<<r.staticBlocked<<','<<r.boxTests<<','<<r.primitiveTests<<','<<r.bytes<<','<<r.peakBvhBytes<<','<<mismatch<<'\n';
        }
        if(scenario=="edit" || scenario=="alpha") {
            Result unsafe=run(base,scenario,seed,3); uint64_t mismatch=0;
            for(size_t i=0;i<rows[0].image.size();++i)
                mismatch+=std::memcmp(&rows[0].image[i],&unsafe.image[i],sizeof(Vec))!=0;
            if(!mismatch) throw std::runtime_error("invalidation counterexample did not affect image");
            std::cout<<scenario<<','<<seed<<",unsafe-no-generation,"<<unsafe.initMs<<','<<unsafe.buildMs<<','
              <<unsafe.renderMs<<','<<unsafe.initMs+unsafe.buildMs+unsafe.renderMs<<','<<unsafe.shadows<<','
              <<unsafe.staticQueries<<','<<unsafe.dynamicQueries<<','<<unsafe.reused<<','<<unsafe.staticBlocked<<','
              <<unsafe.boxTests<<','<<unsafe.primitiveTests<<','<<unsafe.bytes<<','<<unsafe.peakBvhBytes<<','<<mismatch<<'\n';
        }
    }
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
