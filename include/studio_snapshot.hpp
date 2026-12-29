#pragma once
#include "pipeline_store.hpp"
#include "rt.hpp"
#include <sstream>
#include <iostream>
#include <type_traits>

namespace rt {
// Native snapshot of the restricted Blender export. No pointers, BVH nodes
// or GPU addresses. Other scene languages retain the normal parser.
struct StudioSnapshot {
    pso::Entry entry;
    std::vector<unsigned char> data;
    size_t pos=0;
    bool reading=false;
    template<class T> void pod(T& value) {
        static_assert(std::is_trivially_copyable_v<T>);
        block(&value,sizeof(T));
    }
    void block(void* ptr,size_t n) {
        if(!n) return;
        if(reading) {
            if(n>data.size()-pos) throw std::length_error("snapshot");
            std::memcpy(ptr,data.data()+pos,n);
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
            if(n>(data.size()-pos)/sizeof(Item)) throw std::length_error("snapshot array");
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
    void scene(Scene& s) {
        pod(s.width); pod(s.height); pod(s.eye); pod(s.target); pod(s.up);
        pod(s.fov); pod(s.envColor);
        list(s.materials); list(s.lights);
        each(s.materialNames,[&](auto& name){list(name);});
        each(s.materialAlbedoMaps,[&](auto& m){
            pod(m.width); pod(m.height); list(m.mipSize);
            each(m.mips,[&](auto& level){list(level);});
            if(reading) m.pixels=m.mips.at(0);
        });
        list(s.primitives);
    }
    bool prepare(const std::filesystem::path& file) {
        std::ifstream in(file);
        std::string line,op,tag,name;
        std::vector<char> buf(1<<20);
        bool studio=false;
        while(std::getline(in,line)) {
            entry.add(line.data(),line.size());
            std::istringstream fields(line);
            if(!(fields>>op)) continue;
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
                    name!="varnish" && name!="hair")) return false;
            } else if(op!="size" && op!="env" && op!="camera" && op!="triangle") return false;
        }
        entry.word(sizeof(Material)); entry.word(sizeof(Primitive));
        entry.maxBytes=size_t(2)<<30;
        return in.eof() && studio;
    }
    bool load(Scene& s,const std::string& file) {
        pso::Options opt{true,std::getenv("RT_STUDIO_SNAPSHOT")};
        if(!opt.active() || s.buildRevision || !prepare(file)) return false;
        data=entry.read(opt,"studio-scene-v1");
        if(!data.empty()) {
            try {
                Scene restored;
                reading=true;
                scene(restored);
                if(pos!=data.size()) return false;
                // The allowed material set contains no cloth, but DXR indexes
                // the two derived arrays unconditionally for every material.
                restored.clothNormalMask.resize(restored.materials.size());
                restored.clothMultipleObjects.resize(restored.materials.size());
                restored.buildRevision=1;
                s=std::move(restored);
                std::cerr<<"studio_scene_cache=hit bytes="<<data.size()<<"\n";
                return true;
            } catch(...) { return false; }
        }
        s.load(file);
        if(!s.primitiveObjects.empty() || s.aperture!=0 ||
           std::any_of(s.materials.begin(),s.materials.end(),[](const auto& m){return m.detail==15 || m.detail==18;})) return true;
        try {
            size_t estimate=s.primitives.size()*sizeof(Primitive)+1024*1024;
            for(auto& m:s.materialAlbedoMaps) {
                for(auto& level:m.mips) estimate+=level.size()*sizeof(Vec);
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
