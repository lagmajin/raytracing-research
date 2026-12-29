#pragma once
#include "pipeline_store.hpp"
#include "studio_slice.hpp"
#include <cmath>
#include <iostream>
#include <algorithm>
#include <cstdlib>
#include <numeric>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <vector>

namespace wave_studio {
struct LocalStudy {
    unsigned route=0,rows=8;
    unsigned mask=0;
    bool fused(unsigned bounce) const { return bounce<32 && ((mask>>bounce)&1u); }
    bool inlineShadow(unsigned bounce,bool last) const { return fused(bounce) || route==7 || (route==8 && last); }
    void configure(bool local) {
        const char* mode=std::getenv("RT_STUDIO_LOCAL");
        if(!mode) return;
        if(!local || std::getenv("RT_STUDIO_GRAPH") || std::getenv("RT_STUDIO_FIBER") ||
           std::getenv("RT_STUDIO_LINKS") || std::getenv("RT_STUDIO_BOUNCE"))
            throw std::runtime_error("RT_STUDIO_LOCAL requires plain local native Wavefront");
        std::string name(mode);
        if(name.rfind("mask",0)==0) {
            // A fused bounce has no shadow dispatch. Tune only the remaining ones.
            const auto end=name.find(':',4);
            const auto bits=name.substr(4,end-4);
            if(end!=std::string::npos) {
                auto variant=name.substr(end+1);
                if(variant=="lean") route=6;
                else if(variant=="32") rows=4;
                else if(variant=="128") rows=16;
                else throw std::runtime_error("Invalid separate shadow variant");
            }
            if(bits.empty() || bits.find_first_not_of("0123456789")!=std::string::npos)
                throw std::runtime_error("Expected decimal shadow mask");
            mask=std::stoul(bits);
        } else if(name=="root") route=1;
        else if(name=="direction") route=2;
        else if(name=="light") route=3;
        else if(name=="endpoint") route=4;
        else if(name=="branch") route=5;
        else if(name=="lean") route=6;
        else if(name=="inline") route=7;
        else if(name=="tail") route=8;
        else if(name=="32") rows=4;
        else if(name=="128") rows=16;
        else if(name!="64") throw std::runtime_error("Invalid RT_STUDIO_LOCAL");
        std::cerr<<"studio_local="<<name<<"\n";
    }
};
// Native strand records never consume triangle UVs or interpolated normals.
// Keep length and normalization together on the GPU for grazing intersections.
inline float fiberRadius2(const float* u) {
    return std::fma(u[2],u[2],std::fma(u[1],u[1],u[0]*u[0]));
}

// Optional local adaptive Wavefront experiments. Scratch follows light records.
inline unsigned experiments(unsigned flags) {
    if ((flags&306u)!=16u) return 0;
    unsigned mode=0;
    for(auto key:{"RT_STUDIO_NRC","RT_STUDIO_PT","RT_STUDIO_GUIDE","RT_STUDIO_DEEP","RT_STUDIO_RAYS"})
        mode=2*mode+unsigned(std::getenv(key)!=nullptr);
    if((mode&1) || std::getenv("RT_STUDIO_GLOSS_COUNTS")) return 8192u;
    unsigned f=mode<<13;
    if(std::getenv("RT_STUDIO_ROULETTE")) f|=262144u;
    if(std::getenv("RT_STUDIO_LIGHT_MAP")) f|=524288u|16384u;
    if(std::getenv("RT_STUDIO_WORLD")) f|=1048576u|131072u;
    if(std::getenv("RT_STUDIO_SPATIAL")) f|=2097152u|65536u;
    if(std::getenv("RT_STUDIO_AUTO")) f|=4194304u|262144u;
    if(std::getenv("RT_STUDIO_LENS")) f|=8388608u;
    if(std::getenv("RT_STUDIO_HITS")) f|=8192u|524288u|16384u|1048576u|131072u|2097152u|65536u;
    return f;
}
// Inverse of the fitted residual ReLU decoder in path_wave.*.
inline uint16_t latent(float r,float g,float b) {
    auto code=[](float x,float h,unsigned k) {
        x=std::clamp(x,0.f,1.f);
        return unsigned(.5f+(x<h ? x*k/h : k+(x-h)*(k-1)/(1-h)));
    };
    return uint16_t(code(r,112.f/255,16)|(code(g,116.f/255,32)<<5)|(code(b,112.f/255,16)<<11));
}
// High quality for normalized Studio maps: preserve the source byte grid.
inline bool qualityAtlas() {
    const char* mode=std::getenv("RT_STUDIO_NTC");
    return mode && std::string(mode)=="quality";
}
inline uint32_t atlasRGB8(float r,float g,float b) {
    auto code=[](float x){return uint32_t(.5f+255.f*std::clamp(x,0.f,1.f));};
    return code(r)|(code(g)<<8)|(code(b)<<16);
}
inline bool compressedAtlas(unsigned f) {
    return (f&2048u) && std::getenv("RT_STUDIO_NTC");
}
inline const char* suffix(unsigned f) {
    if(compressedAtlas(f)) {
        if(f&~8191u) throw std::runtime_error("NTC requires standard native Wavefront");
        if(qualityAtlas()) return std::getenv("RT_STUDIO_GLASS") ? ".wave.qualityglass" : ".wave.quality";
        return std::getenv("RT_STUDIO_GLASS") ? ".wave.ntcglass" : ".wave.ntc";
    }
    if((f&2048u) && std::getenv("RT_STUDIO_GLASS")) {
        if(f&~8191u) throw std::runtime_error("glass shadows need the base native studio shader");
        return ".wave.glass";
    }
    if(f&(~8191u & ~(262144u|4194304u|8388608u))) return ".wave.research";
    return (f&262144u)?".wave.roulette":".wave";
}
inline unsigned scratch(unsigned f) {
    if(f&2097152u) return (f&8192u)?18u:17u;
    if(f&1048576u) return 13u;
    if(f&524288u) return 11u;

    return (f&8192u)?1u:(f&65536u)?10u:(f&16384u)?8u:(f&131072u)?7u:(f&98304u)?5u:0u;
}
// Local static-view sequences. The high bits of the sample word are
// represented exactly by the Vulkan float push constant (at most 24 bits).
struct Sequence {
    unsigned count=1, tag=0, planes=0;
    explicit Sequence(unsigned flags) : planes(scratch(flags)) {
        if((flags&2354u)!=2064u) return;
        if((flags&512u) && std::getenv("RT_STUDIO_BVNDF")) tag|=8388608;
        if((flags&512u) && std::getenv("RT_STUDIO_STRATA")) tag|=524288;
        if((flags&512u) && std::getenv("RT_STUDIO_INDIRECT")) {
            if(planes) throw std::runtime_error("Indirect filter needs exclusive studio history");
            planes=1;
            tag|=1048576|262144;
        }
        if((flags&512u) && (std::getenv("RT_STUDIO_AREA") || std::getenv("RT_STUDIO_EARS"))) {
            if((scratch(flags) && (flags&(~8191u))!=8192u) || std::getenv("RT_STUDIO_FRAMES") || (flags&32u) || (tag&524288))
                throw std::runtime_error("Area/EARS require an exclusive single-frame studio run");
            if(std::getenv("RT_STUDIO_AREA")) { tag|=2097152; planes=3; }
            if(std::getenv("RT_STUDIO_EARS")) { tag|=4194304; planes+=2; }
        }
        if(std::getenv("RT_STUDIO_FOCUS")) tag|=262144;
        if((flags&8192u) && !(flags&2097152u)) {
            if(std::getenv("RT_STUDIO_GLOSS_COUNTS")) tag|=32768;
        } else if(std::getenv("RT_STUDIO_WIDE")) tag|=32768;
        if(std::getenv("RT_STUDIO_INDEPENDENT")) tag|=131072;
        if(std::getenv("RT_STUDIO_STOP") && (flags&1572864u)) {
            tag|=65536;
            planes=18;
        }
        if(const char* value=std::getenv("RT_STUDIO_FRAMES")) {
            if(flags&8192u) throw std::runtime_error("Separate diagnostic and frame passes");
            size_t used=0;
            count=unsigned(std::stoi(value,&used));
            if(value[used]) throw std::runtime_error("Invalid RT_STUDIO_FRAMES");
            if(!count || count>64) throw std::runtime_error("RT_STUDIO_FRAMES needs 1..64");
        }
    }
    // The first pass retires the last sample into Welford/history state.
    // Only the second writes the display plane, overwritten at next primary.
    bool finalOnly=std::getenv("RT_STUDIO_FINAL_ONLY")!=nullptr;
    unsigned resolvePasses(unsigned frame) const {
        return finalOnly && frame+1<count ? 1u : 2u;
    }
    unsigned word(unsigned frame) const { return tag|(frame<<8); }
};
inline void frameTimes(const uint64_t* ticks,unsigned count,double scale,uint64_t mask=~uint64_t(0)) {
    std::cerr<<"studio_frames_ms=";
    for(unsigned i=0;i<count;++i)
        std::cerr<<(i?",":"")<<double((ticks[i+1]-ticks[i])&mask)*scale;
    std::cerr<<"\n";
}
inline void stages(const uint64_t* ticks,unsigned count,double scale,uint64_t mask=~uint64_t(0)) {
    double ms[3]{};
    for(unsigned i=0;i<count;++i) ms[i%3]+=double((ticks[i+1]-ticks[i])&mask)*scale;
    std::cerr<<"studio_stages_ms="<<ms[0]<<","<<ms[1]<<","<<ms[2]<<"\n";
}
constexpr unsigned bytes=1024*16;
// Last 256 float4s are unused by small light trees. Heterogeneous
// transmission or insufficient room keeps the analytic shader.
template<class Scene>
inline unsigned fiberTable(const Scene& scene,std::vector<float>& data) {
    if(!std::getenv("RT_STUDIO_LUT") || data.size()>768*4) return 0;
    float t=-1;
    for(const auto& m:scene.materials) if(m.strand) {
        float x=float(m.coeff[0]);
        if(x!=float(m.coeff[1]) || x!=float(m.coeff[2]) || (t>=0 && t!=x)) return 0;
        t=x;
    }
    if(!(t>0 && t<=1)) return 0;
    data.resize(4096);
    for(unsigned i=0;i<256;++i) {
        double mu=double(i)/255;
        double tau=std::pow(std::max(.0001f,t),std::sqrt(1-(1-mu*mu)/(1.55*1.55)));
        double f=.04652+.95348*std::pow(1-mu,5);
        double loop=f*tau;
        auto p=&data[3072+4*i];
        p[0]=float(f); p[1]=float(tau); p[2]=float(loop);
        p[3]=float((1-f)*(1-f)*tau/(1-loop*loop));
    }
    return 4096;
}

// Fence-completion feedback, with bounded changes to avoid oscillation.
// Only one submitted batch is outstanding. The next is recorded while it runs.
// Use elapsed completion time as a pressure signal, not a GPU occupancy counter.
struct Flow {
    unsigned width=4, recorded=0, pending=0;
    rt::pso::Clock::time_point sent{};
    double budget;
    bool firstAuto=false;
    explicit Flow(unsigned spp):budget(500./std::max(1u,spp)) {
        const char* mode=std::getenv("RT_STUDIO_FLOW");
        if(mode && std::string(mode)=="busy") width=1;
    }
    void tune(unsigned spp) {
        const char* mode=std::getenv("RT_STUDIO_FLOW");
        if(!mode || std::string(mode)!="auto") return;
        int load=studioLoad();
        // Leave a full sample group on unknown load.
        firstAuto=true;
        width=load>=80 ? 4u : load>=45 ? 6u : std::max(1u,spp);
        width=std::min(width,std::max(1u,spp));
        std::cerr<<"studio_pressure_percent="<<load<<" initial_spp="<<width<<"\n";
    }
    bool boundary() { return recorded++==width; }
    void submitted() {
        pending=recorded-1;
        recorded=1;
        sent=rt::pso::Clock::now();
    }
    void completed() {
        double ms=rt::pso::elapsed(sent);
        const double per=ms/pending;
        // The first fence also covers setup (including AS work), so it is
        // not a representative per-sample observation.
        if(firstAuto) firstAuto=false;
        else if(per>budget) width=std::max(1u,width/2);
        else if(per<.7*budget) width=std::min(12u,width*2);
        std::cerr<<"studio_flow_ms="<<ms<<" submitted="<<pending<<" next="<<width<<"\n";
        pending=0;
    }
};

inline void bounceTimes(const uint64_t* ticks,unsigned count,unsigned depth,double scale,uint64_t mask=~uint64_t(0)) {
    std::cerr<<"studio_bounces_ms=";
    for(unsigned d=0;d<depth;++d) {
        double total=0;
        for(unsigned k=3*d;k+3<=count;k+=3*depth)
            total+=double((ticks[k+3]-ticks[k])&mask)*scale;
        std::cerr<<(d?",":"")<<total;
    }
    std::cerr<<"\n";
}
struct Batches {
    unsigned count=2, next=2;
    rt::pso::Clock::time_point start=rt::pso::Clock::now();
    void complete() {
        double ms=rt::pso::elapsed(start);
        if(ms>100) count=std::max(1u,count/2);
        else if(ms<40) count=std::min(16u,2*count);
        next+=count;
        std::cerr<<"studio_batch_ms="<<ms<<" next="<<count<<"\n";
        start=rt::pso::Clock::now();
    }
};
// Each internal node stores two contiguous children, three float4s each.
// Positive links address nodes (one-based), negative links address lights.
inline void buildTree(std::vector<float>& data, unsigned count) {
    if(count<2 || (data.size()+24*(count-1))*sizeof(float)>bytes ||
       std::getenv("RT_STUDIO_LINEAR")) return;
    std::vector<unsigned> ids(count);
    std::iota(ids.begin(),ids.end(),0u);
    const size_t base=data.size();
    auto build=[&](auto&& self,unsigned start,unsigned end,unsigned depth)->int {
        if(end-start==1) return -1-int(ids[start]);
        size_t node=data.size();
        data.resize(node+24);
        unsigned axis=0;
        float widest=-1;
        for(unsigned a=0;a<3;++a) {
            auto pos=[&](unsigned i){return data[4+16*i+a];};
            auto bounds=std::minmax_element(ids.begin()+start,ids.begin()+end,
                [&](unsigned i,unsigned j){return pos(i)<pos(j);});
            float width=pos(*bounds.second)-pos(*bounds.first);
            if(width>widest){widest=width;axis=a;}
        }
        std::stable_sort(ids.begin()+start,ids.begin()+end,[&](unsigned i,unsigned j){
            return data[4+16*i+axis]<data[4+16*j+axis];});
        // Separate distant lights before splitting dense local fixtures.
        // Limit the number of skewed splits by using medians on small ranges.
        unsigned mid=start+(end-start)/2;
        if(depth<3 && end-start>=5) {
            float gap=widest*.4f;
            for(unsigned i=start+1;i<end;++i) {
                float d=data[4+16*ids[i]+axis]-data[4+16*ids[i-1]+axis];
                if(d>gap){gap=d;mid=i;}
            }
        }
        for(unsigned side=0;side<2;++side) {
            unsigned lo=side?mid:start, hi=side?end:mid;
            int link=self(self,lo,hi,depth+1);
            float* b=data.data()+node+side*12;
            b[7]=float(link);
            for(unsigned j=lo;j<hi;++j) {
                const float* l=data.data()+4+16*ids[j];
                float normal[3];
                for(unsigned a=0;a<3;++a){
                    unsigned u=(a+1)%3,v=(a+2)%3;
                    normal[a]=l[4+u]*l[8+v]-l[4+v]*l[8+u];
                    b[a]+=l[a]/float(hi-lo);
                }
                float area=std::hypot(normal[0],normal[1],normal[2]);
                float flux=(.25f*l[12]+.55f*l[13]+.20f*l[14])*(l[3]>0?1.f:area);
                b[3]+=std::max(1e-8f,flux);
                b[8]=std::max(b[8],.25f*area+l[15]*l[15]);
                if(link<0 && area>0)
                    for(unsigned a=0;a<3;++a)b[4+a]=normal[a]/area;
            }
            for(unsigned j=lo;j<hi;++j){
                const float* l=data.data()+4+16*ids[j];
                float r2=0;
                for(unsigned a=0;a<3;++a)r2+=(l[a]-b[a])*(l[a]-b[a]);
                b[8]=std::max(b[8],r2);
            }
        }
        return 1+int((node-base)/24);
    };
    build(build,0,count,0);
    data[3]=std::getenv("RT_STUDIO_SINGLE") ? 2.f : 1.f;
}
inline std::vector<float> read(std::filesystem::path scene) {
    std::ifstream file(scene.replace_extension(".wfl"));
    rt::pso::Options opt{true,std::getenv("RT_STUDIO_SNAPSHOT")};
    rt::pso::Entry lights;
    if(opt.active() && file && std::filesystem::file_size(scene)<=65536) {
        std::string raw((std::istreambuf_iterator<char>(file)),{});
        file.clear(); file.seekg(0);
        lights.add(raw.data(),raw.size());
        lights.word(std::getenv("RT_STUDIO_SINGLE")!=nullptr);
        lights.word(std::getenv("RT_STUDIO_LINEAR")!=nullptr);
        lights.maxBytes=bytes;
        auto blob=lights.read(opt,"studio-lights-v1");
        if(blob.size()>=20*sizeof(float) && blob.size()%sizeof(float)==0) {
            std::vector<float> cached(blob.size()/sizeof(float));
            std::memcpy(cached.data(),blob.data(),blob.size());
            return cached;
        }
    }
    unsigned count;
    std::vector<float> data(4);
    if(!(file>>count>>data[1]>>data[2]) || count==0 || count>255 ||
       !(data[1]>=0 && data[2]>0))
        throw std::runtime_error("invalid Wavefront studio light/lens header");
    data[0]=float(count);
    data.resize(4+count*16);
    for(size_t i=4;i<data.size();++i)
        if(!(file>>data[i]) || !std::isfinite(data[i]))
            throw std::runtime_error("invalid Wavefront studio light record");
    buildTree(data,count);
    lights.write(data.data(),data.size()*sizeof(float));
    return data;
}
}
