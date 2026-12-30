#pragma once
#include "pipeline_store.hpp"
#include "rt.hpp"
#include <sstream>
#include <iostream>
#include <type_traits>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#endif

namespace rt {
// Native snapshot of the restricted Blender export. No pointers, BVH nodes
// or GPU addresses. Other scene languages retain the normal parser.
struct StudioSnapshot {
    pso::Entry entry;
    std::vector<unsigned char> data;
    const unsigned char* payload=nullptr;
    size_t length=0;
#ifdef _WIN32
    const void* view=nullptr;
    ~StudioSnapshot() { if(view) UnmapViewOfFile(view); }
    bool map(const pso::Options& opt,const char* prefix="studio-scene-v2",bool contentKey=false) {
        entry.path=std::filesystem::path(opt.directory)/(std::string(prefix)+"-"+std::to_string(entry.key)+".bin");
        HANDLE h=CreateFileW(entry.path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_DELETE,
                             nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
        if(h==INVALID_HANDLE_VALUE) return false;
        LARGE_INTEGER size{};
        using Header=pso::Entry::Header;
        HANDLE section=nullptr;
        if(GetFileSizeEx(h,&size) && size.QuadPart>int64_t(sizeof(Header)) &&
           uint64_t(size.QuadPart)<=sizeof(Header)+entry.maxBytes)
            section=CreateFileMappingW(h,nullptr,PAGE_READONLY,0,0,nullptr);
        CloseHandle(h);
        if(!section) return false;
        view=MapViewOfFile(section,FILE_MAP_READ,0,0,0);
        CloseHandle(section);
        if(!view) return false;
        Header meta;
        std::memcpy(&meta,view,sizeof(meta));
        auto p=static_cast<const unsigned char*>(view)+sizeof(meta);
        if(meta[0]!=pso::Entry::magic || meta[1]!=entry.key ||
           meta[2]!=size_t(size.QuadPart)-sizeof(meta) || (contentKey && meta[3]!=entry.key) || pso::hash(p,meta[2])!=meta[3]) return false;
        payload=p;
        length=meta[2];
        return true;
    }
#endif
    size_t pos=0;
    bool reading=false;
    template<class T> void pod(T& value) {
        static_assert(std::is_trivially_copyable_v<T>);
        block(&value,sizeof(T));
    }
    void block(void* ptr,size_t n) {
        if(!n) return;
        if(reading) {
            if(n>length-pos) throw std::length_error("snapshot");
            std::memcpy(ptr,payload+pos,n);
            pos+=n;
        } else {
            if(n>entry.maxBytes-data.size()) throw std::length_error("snapshot");
            auto bytes=static_cast<unsigned char*>(ptr);
            data.insert(data.end(),bytes,bytes+n);
        }
    }
    template<class T> void list(T& v) {
        using Item=typename T::value_type;
        static_assert(std::is_trivially_copyable_v<Item>);
        size_t n=v.size();
        pod(n);
        if(reading) {
            if(n>(length-pos)/sizeof(Item)) throw std::length_error("snapshot array");
            v.resize(n);
        }
        block(v.data(),n*sizeof(Item));
    }
    template<class T,class Func> void each(T& v,Func fn) {
        size_t n=v.size();
        pod(n);
        if(n>65536) throw std::length_error("snapshot count");
        if(reading) v.resize(n);
        for(auto& x:v) fn(x);
    }
    // PFM samples originate as floats. Keep geometry in double precision
    // to avoid changing shared edges. Coarser mip averages are rounded once.
    void pixels(std::vector<Vec>& v) {
        size_t n=v.size();
        pod(n);
        using RGB=std::array<float,3>;
        if(reading) {
            if(n>(length-pos)/sizeof(RGB)) throw std::length_error("snapshot pixels");
            v.resize(n);
        } else {
            if(n>(entry.maxBytes-data.size())/sizeof(RGB)) throw std::length_error("snapshot pixels");
            pos=data.size();
            data.resize(pos+n*sizeof(RGB));
        }
        for(auto& c:v) {
            RGB rgb;
            if(reading) {
                std::memcpy(&rgb,payload+pos,sizeof(rgb));
                c={rgb[0],rgb[1],rgb[2]};
            } else {
                rgb={float(c.x),float(c.y),float(c.z)};
                std::memcpy(data.data()+pos,&rgb,sizeof(rgb));
            }
            pos+=sizeof(rgb);
        }
    }
    void scene(Scene& s) {
        pod(s.width); pod(s.height); pod(s.eye); pod(s.target); pod(s.up);
        pod(s.fov); pod(s.envColor);
        list(s.materials); list(s.lights);
        each(s.materialNames,[&](auto& name){list(name);});
        each(s.materialAlbedoMaps,[&](auto& m){
            pod(m.width); pod(m.height); list(m.mipSize);
            each(m.mips,[&](auto& level){pixels(level);});
            if(reading) m.pixels=m.mips.at(0);
        });
        list(s.primitives);
    }
    bool prepare(const std::filesystem::path& file) {
        std::ifstream in(file);
        std::string line,op,tag,name;
        std::vector<char> buf(1<<20);
        const bool gpu=std::getenv("RT_GPU_BINARY")!=nullptr;
        bool studio=gpu;
        if(gpu) entry.word(0x47505503u);
        while(std::getline(in,line)) {
            if(gpu) entry.word(line.size());
            entry.add(line.data(),line.size());
            std::istringstream fields(line);
            if(!(fields>>op)) continue;
            if(gpu && (op[0]=='#' || op=="quad" || op=="sphere")) continue;
            if(op=="obj" || op=="albedo-map") {
                if(!(fields>>tag>>name)) return false;
                std::ifstream src(file.parent_path()/name,std::ios::binary);
                while(src) {
                    src.read(buf.data(),buf.size());
                    if(src.gcount()) entry.add(buf.data(),size_t(src.gcount()));
                }
                if(!src.eof() || src.bad()) return false;
                studio|=op=="albedo-map";
            } else if(op=="material") {
                if(!(fields>>tag>>name) || (name!="diffuse" && name!="light" &&
                    name!="varnish" && name!="hair" && !(gpu && (name=="ggx" || name=="glass" || name=="mirror")))) return false;
            } else if(op!="size" && op!="env" && op!="camera" && op!="triangle") return false;
        }
        entry.word(sizeof(Material)); entry.word(sizeof(Primitive));
        entry.maxBytes=size_t(2)<<30;
        return in.eof() && studio;
    }
    bool load(Scene& s,const std::string& file) {
        auto dir=std::getenv("RT_GPU_BINARY");
        pso::Options opt{true,dir ? dir : std::getenv("RT_STUDIO_SNAPSHOT")};
        if(!opt.active() || s.buildRevision || !prepare(file)) return false;
#ifdef _WIN32
        if(!std::getenv("RT_STUDIO_BUFFERED")) map(opt);
        else
#endif
        {
            data=entry.read(opt,"studio-scene-v2");
            payload=data.data();
            length=data.size();
        }
        if(length) {
            try {
                Scene restored;
                reading=true;
                scene(restored);
                if(pos!=length) return false;
                // The allowed material set contains no cloth, but DXR indexes
                // the two derived arrays unconditionally for every material.
                restored.clothNormalMask.resize(restored.materials.size());
                restored.clothMultipleObjects.resize(restored.materials.size());
                restored.buildRevision=1;
                s=std::move(restored);
                std::cerr<<"studio_scene_cache=hit bytes="<<length<<"\n";
                return true;
            } catch(...) { return false; }
        }
        s.load(file);
        if(!s.primitiveObjects.empty() || s.aperture!=0 ||
           std::any_of(s.materials.begin(),s.materials.end(),[](const auto& m){return m.detail==15 || m.detail==18;})) return true;
        try {
            size_t estimate=s.primitives.size()*sizeof(Primitive)+1024*1024;
            for(auto& m:s.materialAlbedoMaps) {
                for(auto& level:m.mips) estimate+=level.size()*3*sizeof(float);
            }
            if(estimate>entry.maxBytes) return true;
            data.reserve(estimate);
            scene(s);
            entry.write(data.data(),data.size());
            std::cerr<<"studio_scene_cache=miss bytes="<<entry.bytes<<"\n";
        } catch(...) {} // cache creation is optional
        return true;
    }
};
}
