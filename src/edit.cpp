#include "rt.hpp"
#include <chrono>
#include <cstring>
#include <iostream>
#include <stdexcept>

using namespace rt;
using Clock=std::chrono::steady_clock;
constexpr int spp=4, depth=8;
struct Result {
    std::vector<Vec> image;
    double ms;
    uint64_t rays,reused,wrong;
};
struct Run {
    int levels=depth;
    ShadowHistory h;
    std::vector<ShadowHistory::Entry> slots;
    Result draw(const Scene& base,int prev,int next,double radius,int seed,unsigned frame,bool cache,bool audit,double tau) {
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
            h=ShadowHistory{};
            h.frame=frame;
            h.levels=levels;
            h.audit=audit;
            if(prev) h.changed.add(sphere(prev).bounds());
            if(next) h.changed.add(sphere(next).bounds());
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
        return out;
    }
};
int main(int argc,char**) {
    Scene base;
    base.load("scenes/cornell.rt");
    std::cout<<"radius,independent,tau,seed,frame,base_ms,cache_ms,rays,reused,wrong,max_delta,bytes\n";
    const int pos[]={0,0,-1,1,0};
    for(double radius:{0.05,0.35}) for(int independent:{0,1}) for(double tau:{0.,0.5})
    for(int seed=21;seed<=29;++seed) {
        Run plain,cached,audit;
        if(argc>1) cached.levels=audit.levels=1;
        for(unsigned f=1;f<=4;++f) {
            auto render=[&](Run& run,bool use,bool check=false){
                return run.draw(base,pos[f-1],pos[f],radius,seed+independent*100*f,f,use,check,tau);
            };
            Result a,b;
            if((seed+f)%2) { a=render(plain,false); b=render(cached,true); }
            else { b=render(cached,true); a=render(plain,false); }
            auto c=render(audit,true,true);
            if(c.wrong || c.reused!=b.reused || a.rays!=b.rays+b.reused ||
               std::memcmp(a.image.data(),b.image.data(),a.image.size()*sizeof(Vec)))
                throw std::runtime_error("visibility or RGB mismatch");
            std::cout<<radius<<','<<independent<<','<<tau<<','<<seed<<','<<f<<','<<a.ms<<','
                     <<b.ms<<','<<a.rays<<','<<b.reused<<','<<c.wrong<<",0,"
                     <<cached.slots.capacity()*sizeof(ShadowHistory::Entry)<<'\n';
        }
    }
}
