#include "rt.hpp"
#include "camera2d.h"
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <random>
#include <stdexcept>
#include <utility>

using namespace rt;
using Clock=std::chrono::steady_clock;
static double elapsed(Clock::time_point a,Clock::time_point b) {
    return std::chrono::duration<double,std::milli>(b-a).count();
}

static std::vector<Ray> capture(const Scene& s,uint32_t seed,int spp,bool grid) {
    RayStream rays;
    Options opt;
    opt.pathSobol=true;
    opt.lightSampling=grid?LightSampling::Grid:LightSampling::Power;
    opt.maxDepth=6;
    Stats stats; stats.stream=&rays;
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        uint64_t index=size_t(y)*s.width+x;
        auto key=camera2d::cameraHash(uint32_t(index)^camera2d::cameraHash(seed));
        for(int k=0;k<spp;k++) {
            Rng rng(seed ^ ((index+1)*0xd2b74407b1ce6e93ULL)
                         ^ ((uint64_t(k)+1)*0x9e3779b97f4a7c15ULL));
            rng.uniform(); rng.uniform();
            opt.sampleId=k; opt.scramble=key;
            double u=(camera2d::cameraSobol(k,0,key)+.5)/8388608.;
            double v=(camera2d::cameraSobol(k,1,key)+.5)/8388608.;
            trace(s,cameraRay(s,x+u,y+v),rng,opt,stats);
        }
    }
    if(stats.shadow!=rays.shadow.size()) {
        std::cerr<<"shadow count "<<stats.shadow<<" captured "<<rays.shadow.size()<<'\n';
        throw std::runtime_error("incomplete capture");
    }
    return std::move(rays.shadow);
}

static uint32_t spread(uint32_t x) {
    x&=1023; x=(x|(x<<16))&0x030000ff;
    x=(x|(x<<8))&0x0300f00f; x=(x|(x<<4))&0x030c30c3;
    return (x|(x<<2))&0x09249249;
}
static uint32_t morton(Vec v,Vec lo,Vec hi,int bits=10) {
    uint32_t q[3]{};
    int max=(1<<bits)-1;
    for(int a=0;a<3;a++) {
        double t=hi[a]>lo[a] ? (v[a]-lo[a])/(hi[a]-lo[a]) : 0;
        q[a]=uint32_t(std::clamp(t,0.,1.)*max);
    }
    return spread(q[0])|(spread(q[1])<<1)|(spread(q[2])<<2);
}
enum Key { Original,Direction,Origin,Endpoint,DirectionOrigin };
static const char* keyName[]={"original","direction","origin","endpoint","direction_origin"};
struct Method {
    Key key; unsigned width; bool coherent; size_t window;
    int bins=0; bool counting=false;
};
struct Timing { double prep,trace,scatter,total; };

int main(int argc,char** argv) try {
    if(argc!=7 && argc!=8 && argc!=9)
        throw std::runtime_error("usage: rt_stream_sort scene output seed spp rounds grid|power [bucket|bucket-focus|plain [ray-dump-path]]");
    bool focus=argc>=8 && std::string(argv[7])=="bucket-focus";
    bool bucketMode=argc>=8 && (std::string(argv[7])=="bucket" || focus);
    bool plainMode=argc>=8 && std::string(argv[7])=="plain";
    bool dumpMode=argc>=8 && std::string(argv[7])=="dump";
    if(argc>=8 && !bucketMode && !plainMode && !dumpMode) throw std::runtime_error("unknown mode");
    const char* dumpPath=argc==9 ? argv[8] : nullptr;
    uint32_t seed=uint32_t(std::stoul(argv[3]));
    int spp=std::stoi(argv[4]),rounds=std::stoi(argv[5]);
    bool grid=std::string(argv[6])=="grid";
    if(spp<1 || spp>256 || rounds<1 || (!grid && std::string(argv[6])!="power"))
        throw std::runtime_error("invalid arguments");
    Scene cpu; cpu.load(argv[1]);
    if(cpu.medium.enabled || cpu.lights.empty() || !Scene::hasAvx2())
        throw std::runtime_error("lit surfaces and AVX2 required");
    cpu.sah=cpu.eight=cpu.avx=cpu.compact=cpu.adaptive=cpu.cacheFaces=cpu.reciprocal=true;
    cpu.sphereMode=2; cpu.minLanes=3; cpu.build();
    if(grid) cpu.buildEmitterGrid(1,false);
    auto rays=capture(cpu,seed,spp,grid);
    if(rays.empty()) throw std::runtime_error("empty shadow stream");
    if(dumpPath) {
        std::ofstream dump(dumpPath,std::ios::binary);
        dump.exceptions(std::ios::failbit|std::ios::badbit);
        dump.write(reinterpret_cast<const char*>(rays.data()),std::streamsize(rays.size()*sizeof(Ray)));
    }
    if(dumpMode) {
        if(!dumpPath) throw std::runtime_error("dump mode requires ray-dump-path");
        std::cout<<"captured_shadow_rays "<<rays.size()<<'\n';
        return 0;
    }
    Scene emb=cpu; emb.buildEmbree(false,false,EmitterPolicy::Plane);
    Box box; for(const auto& p:cpu.primitives) box.add(p.bounds());
    Vec dirLo{-1,-1,-1},dirHi{1,1,1};
    size_t n=rays.size();
    std::vector<Ray> gathered(n);
    std::vector<Hit> hits(n),reference(n);
    std::vector<unsigned char> scattered(n);
    std::vector<std::pair<uint64_t,size_t>> index(n);
    std::vector<unsigned short> bucketKeys(n);
    Stats st; emb.queryBatch(rays.data(),reference.data(),n,1,false,true,st);
    size_t cpuMismatch=0;
    for(size_t i=0;i<n;i++) {
        Hit h; Stats stats;
        bool b=cpu.occludedToEmitter(rays[i],h,stats);
        cpuMismatch+=b!=(reference[i].primitive>=0);
    }
    std::vector<Method> methods{{Original,1,false,0}};
    for(unsigned width:{4u,8u}) for(bool coherent:{false,true})
        methods.push_back({Original,width,coherent,0});
    if(focus) {
        for(bool counting:{false,true}) methods.push_back({Origin,8,false,4096,4,counting});
    } else if(bucketMode) {
        for(Key key:{Direction,Origin})
            for(size_t window:{size_t(256),size_t(4096)}) {
                methods.push_back({key,8,false,window});
                for(int bins:{2,4,8}) for(bool counting:{false,true})
                    methods.push_back({key,8,false,window,bins,counting});
            }
    } else for(Key key:{Direction,Origin,Endpoint,DirectionOrigin})
        for(size_t window:{size_t(256),size_t(4096)})
            for(bool coherent:{false,true}) methods.push_back({key,8,coherent,window});
    auto keyFor=[&](const Ray& r,Key key) -> uint64_t {
        if(key==Direction) return morton(r.d,dirLo,dirHi);
        if(key==Origin) return morton(r.o,box.lo,box.hi);
        if(key==Endpoint) return morton(r.o+r.d*r.hi,box.lo,box.hi);
        if(key==DirectionOrigin)
            return (uint64_t(morton(r.d,dirLo,dirHi,5))<<30)|morton(r.o,box.lo,box.hi);
        return 0;
    };
    double originScale[3];
    for(int a=0;a<3;a++) originScale[a]=box.hi[a]>box.lo[a] ? 1/(box.hi[a]-box.lo[a]) : 0;
    auto bucketFor=[&](const Ray& r,Key key,int bins) {
        Vec v=key==Direction?r.d:r.o;
        unsigned result=0;
        for(int a=0;a<3;a++) {
            double t=key==Direction ? (v[a]+1)*.5 : (v[a]-box.lo[a])*originScale[a];
            unsigned q=std::min(unsigned(bins-1),unsigned(std::clamp(t,0.,1.)*bins));
            result=result*unsigned(bins)+q;
        }
        return result;
    };
    auto run=[&](const Method& m,bool check) {
        auto t0=Clock::now();
        if(m.key!=Original) {
            for(size_t first=0;first<n;first+=m.window) {
                size_t end=std::min(n,first+m.window);
                if(m.counting) {
                    // Stable counting partition, with the same tie order as pair sorting.
                    size_t offsets[512];
                    int count=m.bins*m.bins*m.bins;
                    std::fill_n(offsets,count,size_t(0));
                    for(size_t i=first;i<end;i++) {
                        auto k=bucketFor(rays[i],m.key,m.bins);
                        bucketKeys[i]=static_cast<unsigned short>(k);
                        ++offsets[k];
                    }
                    size_t pos=first;
                    for(int k=0;k<count;k++) {
                        size_t size=offsets[k]; offsets[k]=pos; pos+=size;
                    }
                    for(size_t i=first;i<end;i++) index[offsets[bucketKeys[i]]++]={0,i};
                } else {
                    for(size_t i=first;i<end;i++)
                        index[i]={m.bins?bucketFor(rays[i],m.key,m.bins):keyFor(rays[i],m.key),i};
                    std::sort(index.begin()+first,index.begin()+end);
                }
                for(size_t i=first;i<end;i++) gathered[i]=rays[index[i].second];
            }
        }
        auto t1=Clock::now();
        Stats stats;
        emb.queryBatch(m.key==Original?rays.data():gathered.data(),hits.data(),n,
                       m.width,m.coherent,true,stats);
        auto t2=Clock::now();
        if(m.key!=Original) for(size_t i=0;i<n;i++) scattered[index[i].second]=hits[i].primitive>=0;
        auto t3=Clock::now();
        if(check) for(size_t i=0;i<n;i++) {
            bool visibleHit=m.key==Original ? hits[i].primitive>=0 : scattered[i]!=0;
            if(visibleHit!=(reference[i].primitive>=0))
                throw std::runtime_error("reordered visibility mismatch");
        }
        return Timing{elapsed(t0,t1),elapsed(t1,t2),elapsed(t2,t3),elapsed(t0,t3)};
    };
    // Coarse direction agreement within packets is a proxy, not Embree lane activity.
    std::vector<double> directionAgreement;
    std::vector<size_t> sortedPermutation;
    for(const auto& m:methods) {
        run(m,true);
        if(m.bins) {
            if(!m.counting) {
                sortedPermutation.resize(n);
                for(size_t i=0;i<n;i++) sortedPermutation[i]=index[i].second;
            } else for(size_t i=0;i<n;i++)
                if(sortedPermutation[i]!=index[i].second)
                    throw std::runtime_error("counting permutation mismatch");
        }
        size_t same=0,pairs=0;
        for(size_t first=0;first<n;first+=m.width)
            for(size_t a=first;a<std::min(n,first+m.width);a++)
                for(size_t b=a+1;b<std::min(n,first+m.width);b++) {
                    size_t ia=m.key==Original?a:index[a].second;
                    size_t ib=m.key==Original?b:index[b].second;
                    same+=morton(rays[ia].d,dirLo,dirHi,3)==morton(rays[ib].d,dirLo,dirHi,3);
                    ++pairs;
                }
        directionAgreement.push_back(pairs?double(same)/pairs:0);
    }
    std::ofstream out(argv[2]); out.exceptions(std::ios::failbit|std::ios::badbit);
    out<<std::setprecision(12)<<"{\"rays\":"<<n<<",\"cpu_visibility_mismatches\":"<<cpuMismatch
       <<",\"methods\":[";
    for(size_t i=0;i<methods.size();i++) {
        const auto& m=methods[i]; if(i) out<<',';
        out<<"{\"key\":\""<<keyName[m.key]<<"\",\"width\":"<<m.width
           <<",\"coherent\":"<<m.coherent<<",\"window\":"<<m.window
           <<",\"bins_per_axis\":"<<m.bins<<",\"counting\":"<<m.counting
           <<",\"valid_lanes\":"<<n<<",\"slots\":"<<((n+m.width-1)/m.width*m.width)
           <<",\"direction_pair_agreement\":"<<directionAgreement[i]<<'}';
    }
    out<<"],\"rounds\":[";
    std::vector<size_t> order(methods.size()); std::iota(order.begin(),order.end(),0);
    std::mt19937 rng(seed);
    for(int round=0;round<rounds;round++) {
        std::shuffle(order.begin(),order.end(),rng);
        if(round) out<<','; out<<'[';
        for(size_t j=0;j<order.size();j++) {
            size_t i=order[j]; Timing t=run(methods[i],false);
            if(j) out<<',';
            out<<'['<<i<<','<<t.prep<<','<<t.trace<<','<<t.scatter<<','<<t.total<<']';
        }
        out<<']';
    }
    out<<"]}\n";
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
