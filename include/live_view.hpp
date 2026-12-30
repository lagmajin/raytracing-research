#pragma once
#include "rt.hpp"
#include "wave_studio.hpp"
#include <array>
#include <cstring>
#include <iostream>
#include <sstream>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace rt {
inline void waitForMisShaders() {
    std::string command;
    if(!std::getline(std::cin,command) || command!="mis_ready")
        throw std::runtime_error("MIS compilation cancelled");
}
// Commands use absolute offsets from the loaded pose, avoiding drift.
// Read mapped RGBA once, in forward order, including on write-combined heaps.
inline void saveStudio(const char* path,int width,int height,const float* rgba) {
#ifdef _WIN32
    // The Studio client owns this mapping until view_done. Require a matching
    // shape before copying, even when the requested byte size rounds to a page.
    if(const char* name=std::getenv("RT_STUDIO_RGBA_MAP")) {
        const size_t bytes=size_t(width)*height*4*sizeof(float);
        HANDLE h=OpenFileMappingA(FILE_MAP_WRITE,FALSE,name);
        if(!h) throw std::runtime_error("Studio RGBA mapping unavailable");
        void* ptr=MapViewOfFile(h,FILE_MAP_WRITE,0,0,bytes+16);
        CloseHandle(h);
        if(!ptr) throw std::runtime_error("Studio RGBA mapping too small");
        const unsigned shape[]={0x52544731u,unsigned(width),unsigned(height),4u};
        const bool valid=std::memcmp(ptr,shape,16)==0;
        if(valid) std::memcpy(static_cast<char*>(ptr)+16,rgba,bytes);
        UnmapViewOfFile(ptr);
        if(!valid) throw std::runtime_error("Studio RGBA dimensions mismatch");
        return;
    }
#endif
    std::vector<float> rgb(size_t(width)*height*3);
    std::vector<float> row(size_t(width)*4);
    for(int y=0;y<height;++y) {
        std::memcpy(row.data(),rgba+size_t(y)*width*4,row.size()*sizeof(float));
        float* dst=rgb.data()+size_t(height-y-1)*width*3;
        for(int x=0;x<width;++x)
            for(int k=0;k<3;++k) dst[x*3+k]=row[x*4+k]+0.f;
    }
    std::ofstream f(path,std::ios::binary);
    f<<"PF\n"<<width<<" "<<height<<"\n-1.0\n";
    f.write(reinterpret_cast<const char*>(rgb.data()),rgb.size()*sizeof(float));
    f.close();
    if(!f) throw std::runtime_error("studio PFM write failed");
}

inline bool studioServiceSupported(unsigned flags,bool graphSupported=false) {
    constexpr unsigned nativeAdaptive=2048u|512u|16u;
    if((flags&2u) && (flags&96u)) return false;
    if(graphSupported && (flags&2u)) {
        for(auto key:{"RT_STUDIO_GRAPH","RT_STUDIO_INDIRECT","RT_STUDIO_LANES","RT_STUDIO_PAIR"})
            if(std::getenv(key)) return false;
        flags&=~258u;
    }
    // The local resolve reads the immutable accumulation and optional lobe
    // planes. Keep stream/graph layouts and reservoir scratch exclusive.
    if((flags&96u) && (std::getenv("RT_STUDIO_GRAPH") || std::getenv("RT_STUDIO_PAIR") ||
                       std::getenv("RT_STUDIO_LANES"))) return false;
    if((flags&~96u)!=nativeAdaptive) return false;
    if(!graphSupported && std::getenv("RT_STUDIO_GRAPH")) return false;
    for(auto key:{"RT_STUDIO_FRAMES","RT_STUDIO_FLOW","RT_STUDIO_SLICE",
                  "RT_STUDIO_PACE"})
        if(std::getenv(key)) return false;
    const auto research=wave_studio::experiments(flags);
    if(research==32768u || research==131072u || research==(1048576u|131072u))
        return flags==nativeAdaptive && !std::getenv("RT_STUDIO_GRAPH") &&
               !std::getenv("RT_STUDIO_INDIRECT") && !std::getenv("RT_STUDIO_LANES");
    return research==0 || std::getenv("RT_STUDIO_PAIR");
}

struct StudioEdit {
    int light=-1, material=-1;
    float gain=1;
    std::array<float,3> rgb{};
    bool parse(std::istream& in,const Scene& scene,int count) {
        if(!(in>>light>>gain>>material>>rgb[0]>>rgb[1]>>rgb[2]) ||
           light< -1 || light>=count || !(gain>=0 && gain<=1000) ||
           material< -1 || material>=int(scene.materials.size())) return false;
        for(float c:rgb) if(!(c>=0 && c<=1)) return false;
        if(material<0) return true;
        const auto& m=scene.materials[material];
        return m.kind==Kind::Diffuse && !m.strand;
    }
};

struct StudioDelta {
    StudioEdit previous;
    std::vector<float> lights;
    size_t bytes=0;
    // Requests describe absolute overrides, so changing indices also restores the old one.
    template<class Patch>
    void update(const StudioEdit& edit,const Scene& scene,const std::vector<float>& original,Patch patch) {
        lights.clear();
        bytes=0;
        if(edit.light!=previous.light || (edit.light>=0 && edit.gain!=previous.gain)) {
            unsigned count=unsigned(original.at(0));
            lights.assign(original.begin(),original.begin()+4+16*count);
            lights[3]=0;
            if(edit.light>=0) for(unsigned k=0;k<3;++k)
                lights[4+16*edit.light+12+k]*=edit.gain;
            wave_studio::buildTree(lights,count);
            bytes=lights.size()*sizeof(float);
        }
        if(previous.material>=0 && previous.material!=edit.material) {
            auto c=scene.materials[previous.material].color;
            patch(previous.material,std::array<float,3>{float(c.x),float(c.y),float(c.z)});
            bytes+=12;
        }
        if(edit.material>=0 && (previous.material!=edit.material || previous.rgb!=edit.rgb)) {
            patch(edit.material,edit.rgb);
            bytes+=12;
        }
        previous=edit;
    }
};

struct LiveView {
    unsigned variant=0,variantCount=1;
    StudioEdit edit;
    Vec offset{};
    double yaw=0,pitch=0;
    Vec direction(Vec f,Vec r,Vec u) const {
        return (f*std::cos(yaw)+r*std::sin(yaw))*std::cos(pitch)+u*std::sin(pitch);
    }
    bool save=false,readback=true;
    unsigned sampleFrame=0;
    bool accumulating=false;
    bool next(const Scene* studio=nullptr,int lights=0) {
        std::cout<<"view_ready"<<std::endl;
        std::string line;
        while(std::getline(std::cin,line)) {
            std::istringstream input(line);
            std::string op,extra;
            input>>op;
            if(op=="quit") return false;
            unsigned slot=0;
            if(op=="variant") {
                if(variantCount<2 || !(input>>slot>>op) || slot>=variantCount ||
                   (op!="trace" && op!="view" && op!="rotate-trace" && op!="rotate")) {
                    std::cout<<"view_error invalid variant"<<std::endl;
                    continue;
                }
            }
            // A continuation has no pose or edit arguments. Only an explicit
            // begin can start a sequence, and any ordinary view resets it.
            if(op=="continue" && accumulating && sampleFrame<63 && !(input>>extra)) {
                ++sampleFrame;
                return true;
            }
            bool beginSequence=op=="accumulate";
            if(beginSequence) op="rotate";
            StudioEdit nextEdit;
            if(op=="studio" && studio) {
                if(!nextEdit.parse(input,*studio,lights)) {
                    std::cout<<"view_error invalid light or diffuse material"<<std::endl;
                    continue;
                }
                op="rotate";
            }
            Vec v{};
            double y=0,p=0;
            bool pose=op=="rotate" || op=="rotate-step" || op=="rotate-trace";
            if(pose) {
                if(!(input>>y>>p) || !std::isfinite(y) || !std::isfinite(p) || std::abs(p)>=1.55) {
                    std::cout<<"view_error invalid yaw/pitch in radians"<<std::endl;
                    continue;
                }
                op=op=="rotate"?"view":op=="rotate-step"?"step":"trace";
            }
            if((op=="view" || op=="step" || op=="trace") && input>>v.x>>v.y>>v.z &&
               !(input>>extra) && std::max({std::abs(v.x),std::abs(v.y),std::abs(v.z)})<1e12 &&
               std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z)) {
                accumulating=beginSequence;
                sampleFrame=0;
                variant=slot;
                edit=nextEdit;
                offset=v; yaw=y; pitch=p;
                save=op=="view";
                readback=op!="trace";
                return true;
            }
            std::cout<<"view_error expected view|step|trace x y z or quit"<<std::endl;
        }
        return false;
    }
};
}
