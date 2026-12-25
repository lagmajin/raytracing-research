#include "rt.hpp"
#include <chrono>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>

using namespace rt;
using Clock=std::chrono::steady_clock;
constexpr int spp=4, depth=8;
struct Result {
    std::vector<Vec> image;
    double ms=0;
    uint64_t rays=0,reused=0,wrong=0,scanChecks=0,indexBuildUs=0,invalidateUs=0;
};
struct Run {
    int levels=depth;
    ShadowHistory h;
    std::vector<ShadowHistory::Entry> slots;
    Result draw(const Scene& base,int prev,int next,double radius,int seed,unsigned frame,
                bool cache,bool audit,double tau,bool useIndex,bool indexOnce,bool scanPrepass) {
        Result out{};
        out.image.resize(base.width*base.height);
        auto start=Clock::now();
        if(cache && frame==1) slots.resize(out.image.size()*spp*levels);
        Scene s=base;
        auto sphere=[&](int pos) {
            return Primitive{Shape::Sphere,0,{pos*0.15,1.25,0},{},{},radius};
        };
        if(next) s.primitives.push_back(sphere(next));
        s.build();
        Options opt;
        opt.maxDepth=depth;
        opt.shadowRoulette=tau;
        if(cache) {
            // Keep reverse index across frames; invalidate before rendering.
            h.frame=frame;
            h.levels=levels;
            h.audit=audit;
            h.changed=Box{};
            if(prev) h.changed.add(sphere(prev).bounds());
            if(next) h.changed.add(sphere(next).bounds());
            h.reused=0; h.wrong=0; h.scanChecks=0;
            auto t0=Clock::now();
            if(frame>1 && useIndex) {
                // index-once: build once after frame 1 (fixed-ray sequence only), then only invalidate.
                // index (default): rebuild every update to model per-frame slot rewrite cost.
                Box bounds=s.nodes.empty() ? Box{} : s.nodes[0].box;
                bounds.add(h.changed);
                auto tBuild0=Clock::now();
                if(!(indexOnce && frame>2)) h.buildIndex(slots.data(),slots.size(),bounds);
                auto t1=Clock::now();
                h.invalidateByIndex(h.changed,slots.data(),slots.size());
                auto t2=Clock::now();
                out.indexBuildUs=uint64_t(std::chrono::duration<double,std::micro>(t1-tBuild0).count());
                out.invalidateUs=uint64_t(std::chrono::duration<double,std::micro>(t2-t1).count());
            } else if(frame>1 && scanPrepass) {
                auto t1=Clock::now();
                h.invalidateByScan(slots.data(),slots.size());
                auto t2=Clock::now();
                out.invalidateUs=uint64_t(std::chrono::duration<double,std::micro>(t2-t1).count());
            }
            // default (no index, no scanPrepass): lazy invalidation in lookup() per ray.
            opt.history=&h;
        }
        Stats stats;
        for(size_t i=0;i<out.image.size();++i) {
            uint64_t key=seed^((i+1)*0xd2b74407b1ce6e93ULL);
            Rng rng(key),gate(key^0xa0761d6478bd642fULL);
            Vec sum;
            for(int k=0;k<spp;++k) {
                if(cache) h.path=slots.data()+(i*spp+k)*levels;
                double u=rng.uniform(),v=rng.uniform();
                auto r=cameraRay(s,i%s.width+u,i/s.width+v);
                sum=sum+trace(s,r,rng,opt,stats,tau ? &gate : nullptr);
            }
            out.image[i]=sum/spp;
        }
        out.ms=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
        out.rays=stats.shadow;
        out.reused=h.reused;
        out.wrong=h.wrong;
        out.scanChecks=h.scanChecks;
        return out;
    }
};
int main(int argc,char** argv) {
    bool first=false, indexMode=false, indexOnce=false, scanPrepass=false;
    for(int i=1;i<argc;++i) {
        std::string a=argv[i];
        if(a=="first") first=true;
        else if(a=="index") indexMode=true;
        else if(a=="index-once") { indexMode=true; indexOnce=true; }
        else if(a=="scan") scanPrepass=true; // explicit pre-pass invalidation (for comparison)
        else throw std::runtime_error("unknown arg: "+a);
    }
    Scene base;
    base.load("scenes/cornell.rt");
    std::cout<<"mode,radius,independent,tau,seed,frame,base_ms,cache_ms,rays,reused,wrong,scan_checks,index_build_us,invalidate_us,max_delta,bytes\n";
    const int pos[]={0,0,-1,1,0};
    for(double radius:{0.05,0.35}) for(int independent:{0,1}) for(double tau:{0.,0.5})
    for(int seed=21;seed<=29;++seed) {
        // index-once assumes fixed rays; only meaningful/correct for independent==0.
        if(indexOnce && independent!=0) continue;
        Run plain,cached,audit;
        if(first) cached.levels=audit.levels=1;
        for(unsigned f=1;f<=4;++f) {
            auto render=[&](Run& run,bool use,bool check=false){
                return run.draw(base,pos[f-1],pos[f],radius,seed+independent*100*f,f,use,check,tau,indexMode,indexOnce,scanPrepass);
            };
            Result a,b;
            if((seed+f)%2) { a=render(plain,false); b=render(cached,true); }
            else { b=render(cached,true); a=render(plain,false); }
            auto c=render(audit,true,true);
            if(c.wrong || c.reused!=b.reused || a.rays!=b.rays+b.reused ||
               std::memcmp(a.image.data(),b.image.data(),a.image.size()*sizeof(Vec)))
                throw std::runtime_error("visibility or RGB mismatch");
            std::cout<<(indexOnce?"index-once":indexMode?"index":scanPrepass?"scan-prepass":"lazy")<<','<<radius<<','<<independent<<','<<tau<<','<<seed<<','<<f<<','<<a.ms<<','
                     <<b.ms<<','<<a.rays<<','<<b.reused<<','<<c.wrong<<','<<b.scanChecks<<','
                     <<b.indexBuildUs<<','<<b.invalidateUs<<",0,"
                     <<cached.slots.capacity()*sizeof(ShadowHistory::Entry)<<'\n';
        }
    }
}
