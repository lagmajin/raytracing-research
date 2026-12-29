#pragma once
#include "pipeline_store.hpp"
#include <cmath>
#include <algorithm>
#include <cstdlib>
#include <numeric>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <vector>

namespace wave_studio {
constexpr unsigned bytes=1024*16;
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
