#include "rt.hpp"
#include "camera2d.h"
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <random>
#include <stdexcept>

namespace rt {
thread_local std::vector<int> capturedLightIds;
void recordShadowLight(int id) { capturedLightIds.push_back(id); }
}
using namespace rt;
using Clock=std::chrono::steady_clock;
static double ms(Clock::time_point a,Clock::time_point b) {
    return std::chrono::duration<double,std::milli>(b-a).count();
}

static std::vector<Ray> capture(const Scene& s,uint32_t seed,int spp,bool grid) {
    RayStream rays;
    Options opt; opt.pathSobol=true; opt.maxDepth=6;
    opt.lightSampling=grid?LightSampling::Grid:LightSampling::Power;
    Stats stats; stats.stream=&rays;
    capturedLightIds.clear();
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        uint64_t index=size_t(y)*s.width+x;
        auto key=camera2d::cameraHash(uint32_t(index)^camera2d::cameraHash(seed));
        for(int k=0;k<spp;k++) {
            Rng rng(seed ^ ((index+1)*0xd2b74407b1ce6e93ULL)
                         ^ ((uint64_t(k)+1)*0x9e3779b97f4a7c15ULL));
            rng.uniform(); rng.uniform(); opt.sampleId=k; opt.scramble=key;
            double u=(camera2d::cameraSobol(k,0,key)+.5)/8388608.;
            double v=(camera2d::cameraSobol(k,1,key)+.5)/8388608.;
            trace(s,cameraRay(s,x+u,y+v),rng,opt,stats);
        }
    }
    if(stats.shadow!=rays.shadow.size() || rays.shadow.size()!=capturedLightIds.size())
        throw std::runtime_error("capture mismatch");
    return std::move(rays.shadow);
}
struct Queue {
    Ray rays[8]; size_t ids[8]{};
    unsigned count=0; bool active=false;
};
struct Method { unsigned width; bool coherent; size_t window; };
struct Timing { double prep,trace,scatter,total; size_t slots; };

int main(int argc,char** argv) try {
    if(argc!=7) throw std::runtime_error("usage: rt_shadow_id scene output seed spp rounds grid|power");
    uint32_t seed=uint32_t(std::stoul(argv[3]));
    int spp=std::stoi(argv[4]),rounds=std::stoi(argv[5]);
    bool grid=std::string(argv[6])=="grid";
    if(spp<1 || spp>256 || rounds<1 || (!grid && std::string(argv[6])!="power"))
        throw std::runtime_error("invalid arguments");
    Scene cpu; cpu.load(argv[1]);
    if(cpu.medium.enabled || cpu.lights.empty() || !Scene::hasAvx2())
        throw std::runtime_error("lit surface scene and AVX2 required");
    cpu.sah=cpu.eight=cpu.avx=cpu.compact=cpu.adaptive=cpu.cacheFaces=cpu.reciprocal=true;
    cpu.sphereMode=2; cpu.minLanes=3; cpu.build();
    if(grid) cpu.buildEmitterGrid(1,false);
    auto rays=capture(cpu,seed,spp,grid);
    size_t n=rays.size(), lights=cpu.lights.size();
    if(!n) throw std::runtime_error("empty stream");
    for(int id:capturedLightIds)
        if(id<0 || size_t(id)>=cpu.lightIndices.size() || cpu.lightIndices[id]<0)
            throw std::runtime_error("invalid light id");
    Scene emb=cpu; emb.buildEmbree(false,false,EmitterPolicy::Plane);
    std::vector<Hit> reference(n);
    Stats st; emb.queryBatch(rays.data(),reference.data(),n,1,false,true,st);
    size_t cpuMismatch=0;
    for(size_t i=0;i<n;i++) {
        Hit h; Stats stats;
        cpuMismatch+=cpu.occludedToEmitter(rays[i],h,stats)!=(reference[i].primitive>=0);
    }
    // Upper bound for padding in the smallest window.
    size_t maxSlots=n+7*std::min(n,((n+255)/256)*lights);
    std::vector<Ray> gathered(maxSlots);
    std::vector<size_t> order(maxSlots),touched;
    std::vector<Hit> hits(maxSlots);
    std::vector<unsigned char> scattered(n);
    std::vector<Queue> queues(lights);
    std::vector<Method> methods{{1,false,0},{4,false,0},{4,true,0},{8,false,0},{8,true,0}};
    for(unsigned width:{4u,8u}) for(size_t window:{size_t(256),size_t(4096),n})
        for(bool coherent:{false,true}) methods.push_back({width,coherent,window});
    auto run=[&](Method m,bool check) {
        auto t0=Clock::now();
        size_t slots=n;
        if(m.window) {
            slots=0;
            auto flush=[&](Queue& q) {
                for(unsigned j=0;j<q.count;j++) {
                    gathered[slots]=q.rays[j]; order[slots++]=q.ids[j];
                }
                for(unsigned j=q.count;j<m.width;j++) {
                    gathered[slots]=Ray{{},{},1,0}; order[slots++]=n;
                }
                q.count=0;
            };
            for(size_t first=0;first<n;first+=m.window) {
                size_t end=std::min(n,first+m.window);
                touched.clear();
                for(size_t i=first;i<end;i++) {
                    auto& q=queues[cpu.lightIndices[capturedLightIds[i]]];
                    if(!q.active) { q.active=true; touched.push_back(cpu.lightIndices[capturedLightIds[i]]); }
                    q.rays[q.count]=rays[i]; q.ids[q.count++]=i;
                    if(q.count==m.width) flush(q);
                }
                for(size_t id:touched) {
                    auto& q=queues[id];
                    if(q.count) flush(q);
                    q.active=false;
                }
            }
            if(slots>maxSlots) throw std::runtime_error("slot overflow");
        }
        auto t1=Clock::now();
        Stats stats;
        emb.queryBatch(m.window?gathered.data():rays.data(),hits.data(),slots,
                       m.width,m.coherent,true,stats);
        auto t2=Clock::now();
        if(m.window) for(size_t j=0;j<slots;j++)
            if(order[j]!=n) scattered[order[j]]=hits[j].primitive>=0;
        auto t3=Clock::now();
        if(check) for(size_t i=0;i<n;i++) {
            bool hit=m.window?scattered[i]!=0:hits[i].primitive>=0;
            if(hit!=(reference[i].primitive>=0)) throw std::runtime_error("visibility mismatch");
        }
        return Timing{ms(t0,t1),ms(t1,t2),ms(t2,t3),ms(t0,t3),slots};
    };
    std::vector<size_t> slots;
    for(auto m:methods) slots.push_back(run(m,true).slots);
    std::ofstream out(argv[2]); out.exceptions(std::ios::failbit|std::ios::badbit);
    out<<std::setprecision(12)<<"{\"rays\":"<<n<<",\"lights\":"<<lights
       <<",\"cpu_visibility_mismatches\":"<<cpuMismatch<<",\"methods\":[";
    for(size_t i=0;i<methods.size();i++) {
        auto m=methods[i]; if(i) out<<',';
        out<<"{\"width\":"<<m.width<<",\"coherent\":"<<m.coherent
           <<",\"window\":"<<m.window<<",\"slots\":"<<slots[i]<<'}';
    }
    out<<"],\"rounds\":[";
    std::vector<size_t> sequence(methods.size()); std::iota(sequence.begin(),sequence.end(),0);
    std::mt19937 rng(seed);
    for(int round=0;round<rounds;round++) {
        std::shuffle(sequence.begin(),sequence.end(),rng);
        if(round) out<<','; out<<'[';
        for(size_t j=0;j<sequence.size();j++) {
            size_t i=sequence[j]; auto t=run(methods[i],false);
            if(j) out<<',';
            out<<'['<<i<<','<<t.prep<<','<<t.trace<<','<<t.scatter<<','<<t.total<<']';
        }
        out<<']';
    }
    out<<"]}\n";
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
