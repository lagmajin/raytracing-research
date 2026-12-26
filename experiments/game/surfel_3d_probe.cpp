// Small, deliberately approximate CPU surfel cache experiment. The sampled
// quantity is point-light direct illumination, not a full GI implementation.
#include "rt.hpp"
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <vector>

using namespace rt;
using Clock=std::chrono::steady_clock;
static double ms(Clock::time_point a,Clock::time_point b) { return std::chrono::duration<double,std::milli>(b-a).count(); }
struct Surface { Vec p,n; int side; };
struct Light { Vec p; double intensity; int generation; };
struct Neighbor { int index=-1; double distance=0; bool visible=false; };
using Neighbors=std::array<Neighbor,2>;
struct Counters { uint64_t shadow=0,connect=0; Stats stats; };
static constexpr double EPS=1e-7;
static Scene scene(bool wallPresent=true) {
    Scene s; Primitive wall{}; wall.shape=Shape::Quad; wall.p={wallPresent?0.:100.,-2,-2}; wall.u={0,4,0}; wall.v={0,0,4};
    s.primitives.push_back(wall); s.build(); return s;
}
static bool segmentClear(const Scene& s,Vec a,Vec b,Counters& counters,bool connectivity) {
    Vec d=b-a; double d2=dot(d,d);
    if(!(d2>1e-24)) return true;
    if(connectivity) ++counters.connect; else ++counters.shadow;
    Ray r{a,d,EPS,1-EPS}; Hit h; return !s.intersect(r,h,counters.stats,false,true);
}
static double exact(const Scene& s,const Surface& q,const Light& l,Counters& c) {
    Vec d=l.p-q.p; const double d2=dot(d,d);
    if(!(d2>1e-20) || !(l.intensity>0)) return 0;
    const double cosine=dot(q.n,d/std::sqrt(d2));
    if(!(cosine>0)) return 0;
    return segmentClear(s,q.p,l.p,c,false) ? l.intensity*cosine/d2 : 0;
}
static std::vector<Surface> points(int n,bool sameFacing) {
    std::vector<Surface> out; out.reserve(size_t(n*n)*2);
    for(int y=0;y<n;++y) for(int z=0;z<n;++z) for(int side=0;side<2;++side) {
        const double py=-1+2.*(y+.5)/n,pz=-1+2.*(z+.5)/n;
        const Vec normal=sameFacing ? Vec{0,0,1} : Vec{side?1.:-1.,0,0};
        out.push_back({{side?.01:-.01,py,pz},normal,side});
    }
    return out;
}
static bool normalDepth(const Surface& q,const Surface& s) {
    // Normal-space depth is insufficient for a thin perpendicular occluder.
    return dot(q.n,s.n)>=.9 && std::abs(dot(q.n,s.p-q.p))<=.20;
}
static std::vector<Neighbors> findNeighbors(const std::vector<Surface>& q,const std::vector<Surface>& surfels,bool filtered) {
    std::vector<Neighbors> result(q.size());
    for(size_t i=0;i<q.size();++i) for(size_t j=0;j<surfels.size();++j) {
        if(filtered && !normalDepth(q[i],surfels[j])) continue;
        const Vec d=q[i].p-surfels[j].p; const double distance=dot(d,d);
        if(distance>.30*.30) continue;
        Neighbor n{int(j),distance,false}; auto& a=result[i];
        if(a[0].index<0 || distance<a[0].distance) { a[1]=a[0]; a[0]=n; }
        else if(a[1].index<0 || distance<a[1].distance) a[1]=n;
    }
    return result;
}
static void connect(const Scene& s,const std::vector<Surface>& q,const std::vector<Surface>& surfels,
                    std::vector<Neighbors>& neighbors,Counters& counts) {
    for(size_t i=0;i<q.size();++i) for(Neighbor& n:neighbors[i]) if(n.index>=0)
        n.visible=segmentClear(s,q[i].p,surfels[size_t(n.index)].p,counts,true);
}
struct Result { double mse=0,maxAbs=0; uint64_t fallback=0; };
static Result lookup(const Scene& s,const Light& light,const std::vector<Surface>& q,const std::vector<Neighbors>& neighbors,
                     const std::vector<double>& values,const std::vector<double>& truth,bool checkVisibility,Counters& counters) {
    Result out;
    for(size_t i=0;i<q.size();++i) {
        double weighted=0,weights=0;
        for(const auto& n:neighbors[i]) if(n.index>=0 && (!checkVisibility || n.visible)) {
            const double w=1./(n.distance+1e-4); weighted+=w*values[size_t(n.index)]; weights+=w;
        }
        double prediction;
        if(weights>0) prediction=weighted/weights;
        else { prediction=exact(s,q[i],light,counters); ++out.fallback; }
        double error=prediction-truth[i]; out.mse+=error*error; out.maxAbs=std::max(out.maxAbs,std::abs(error));
    }
    out.mse/=q.size(); return out;
}
int main() try {
    auto start=Clock::now(); Scene s=scene(); const double sceneMs=ms(start,Clock::now());
    for(bool same:{false,true}) {
        auto q=points(48,same),surfels=points(8,same);
        start=Clock::now(); auto nearest=findNeighbors(q,surfels,false); auto filtered=findNeighbors(q,surfels,true);
        const double neighborMs=ms(start,Clock::now());
        auto staleConnectivity=filtered;
        Scene oldScene=scene(false); Counters oldConnection;
        connect(oldScene,q,surfels,staleConnectivity,oldConnection);
        Counters connection; start=Clock::now(); connect(s,q,surfels,filtered,connection); const double connectMs=ms(start,Clock::now());
        uint64_t rejected=0,wrongAccepted=0;
        for(size_t i=0;i<q.size();++i) for(const auto& n:filtered[i]) if(n.index>=0) {
            rejected+=!n.visible;
            if(q[i].side!=surfels[size_t(n.index)].side && n.visible) ++wrongAccepted;
        }
        if(wrongAccepted) throw std::runtime_error("connectivity crossed the wall");
        if(same && !rejected) throw std::runtime_error("expected thin-wall rejection not seen");
        std::vector<double> ema(surfels.size()),fresh(surfels.size()); int previous=-1;
        const std::array<Light,6> frames={Light{{-2,0,3},8,1},Light{{-2,0,3},8,1},Light{{-2,0,3},0,2},
                                          Light{{-2,0,3},0,2},Light{{-1.5,0,2},8,3},Light{{-1.5,0,2},8,3}};
        std::cout<<"scenario="<<(same?"same_facing":"opposed_faces")<<" scene_ms="<<sceneMs
                 <<" queries="<<q.size()<<" surfels="<<surfels.size()<<" neighbor_build_ms="<<neighborMs
                 <<" connection_ms="<<connectMs<<" connection_rays="<<connection.connect<<" connection_rejected="<<rejected
                 <<" neighbor_bytes="<<filtered.capacity()*sizeof(Neighbors)<<'\n';
        for(size_t f=0;f<frames.size();++f) {
            const auto light=frames[f]; Counters refCounts,updateCounts; std::vector<double> truth(q.size());
            start=Clock::now(); for(size_t i=0;i<q.size();++i) truth[i]=exact(s,q[i],light,refCounts);
            const double referenceMs=ms(start,Clock::now());
            start=Clock::now();
            for(size_t j=0;j<surfels.size();++j) {
                const double v=exact(s,surfels[j],light,updateCounts);
                ema[j]=f==0 ? v : .75*ema[j]+.25*v;
                // Generation-based invalidation discards temporal history;
                // averaging on unchanged frames remains an approximation.
                fresh[j]=(f==0 || light.generation!=previous) ? v : .75*fresh[j]+.25*v;
            }
            const double updateMs=ms(start,Clock::now()); previous=light.generation;
            Counters ncount,dcount,ecount,fcount;
            start=Clock::now(); auto n=lookup(s,light,q,nearest,fresh,truth,false,ncount); const double naiveMs=ms(start,Clock::now());
            start=Clock::now(); auto d=lookup(s,light,q,filtered,fresh,truth,false,dcount); const double depthMs=ms(start,Clock::now());
            start=Clock::now(); auto e=lookup(s,light,q,filtered,ema,truth,true,ecount); const double emaMs=ms(start,Clock::now());
            start=Clock::now(); auto v=lookup(s,light,q,filtered,fresh,truth,true,fcount); const double freshMs=ms(start,Clock::now());
            if(f==0 && same && !(d.mse>v.mse*100)) throw std::runtime_error("missing same-normal thin-wall leak");
            if(f==0 && !same && !(n.mse>d.mse*100)) throw std::runtime_error("missing opposed-normal filtering case");
            if(f==2 && !(e.mse>0 && v.mse==0)) throw std::runtime_error("missing temporal invalidation case");
            if(f==0 && same) {
                Counters staleCounts; auto stale=lookup(s,light,q,staleConnectivity,fresh,truth,true,staleCounts);
                if(!(stale.mse>v.mse*100)) throw std::runtime_error("missing stale-connectivity leak");
                std::cout<<"geometry_edit stale_visibility_mse="<<stale.mse<<" refreshed_visibility_mse="<<v.mse
                         <<" old_connectivity_rays="<<oldConnection.connect<<"\n";
            }
            std::cout<<std::setprecision(9)<<"frame="<<f<<" generation="<<light.generation
                     <<" ref_shadow="<<refCounts.shadow<<" update_shadow="<<updateCounts.shadow
                     <<" reference_ms="<<referenceMs<<" update_ms="<<updateMs
                     <<" naive_mse="<<n.mse<<" normal_depth_mse="<<d.mse<<" visible_ema_mse="<<e.mse
                     <<" visible_reset_mse="<<v.mse<<" visible_reset_max="<<v.maxAbs
                     <<" naive_ms="<<naiveMs<<" normal_depth_ms="<<depthMs<<" visible_ema_ms="<<emaMs<<" visible_reset_ms="<<freshMs
                     <<" fallback="<<v.fallback<<" fallback_shadow="<<fcount.shadow<<'\n';
        }
    }
    Surface q{{-.01,0,0},{0,0,1},0},tilted{{-.01,0,0},unit({.8,0,.6}),0};
    if(normalDepth(q,tilted)) throw std::runtime_error("expected normal-threshold false-rejection");
    std::cout<<"tilted_normal_rejected=1 threshold=.9 dot="<<dot(q.n,tilted.n)<<"\n";
} catch(const std::exception& e) { std::cerr<<"surfel_3d_probe: "<<e.what()<<'\n'; return 1; }
