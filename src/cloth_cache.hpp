#pragma once
#include "cloth_walk.hpp"
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>

namespace rt {
// Opt-in, trusted local storage. The fingerprint selects a directory;
// only a byte-for-byte match of the geometry permits reuse. Never allow
// a scene file to supply a path or overwrite an existing cache entry.
inline uint64_t clothFingerprint(std::string_view bytes) {
    uint64_t h=14695981039346656037ull;
    for(unsigned char c:bytes) h=(h^c)*1099511628211ull;
    return h;
}

inline void loadClothRear(Scene& s) {
    namespace fs=std::filesystem;
    s.clothRearCacheHit=false;
#ifdef _MSC_VER
    char* raw=nullptr;
    size_t count=0;
    if(_dupenv_s(&raw,&count,"RT_CLOTH_CACHE")) return boundClothRear(s);
    std::unique_ptr<char,decltype(&std::free)> storage(raw,&std::free);
    const char* root=storage.get();
#else
    const char* root=std::getenv("RT_CLOTH_CACHE");
#endif
    if(!root || !*root) return boundClothRear(s);

    // Bump the format when eligibility, tolerance or quantization changes.
    // Use native scalar bytes; no struct padding, file timestamps or camera.
    std::string key="cloth-rear-v1";
    std::vector<size_t> faces;
    auto append=[&](auto value) {
        key.append(reinterpret_cast<const char*>(&value),sizeof(value));
    };
    for(size_t i=0;i<s.primitives.size();++i) {
        const auto& p=s.primitives[i];
        auto detail=s.materials[p.material].detail;
        if((detail!=15 && detail!=18) || p.shape==Shape::Sphere || s.clothNormalMask[p.material]) continue;
        std::string_view name;
        if(!s.primitiveObjects.empty()) name=s.primitiveObjects[i];
        if(name.size()>65536 || key.size()>64*1024*1024) return boundClothRear(s);
        faces.push_back(i);
        append(uint32_t(p.shape)); append(p.material); append(detail);
        for(Vec v:{p.p,p.u,p.v}) { append(v.x); append(v.y); append(v.z); }
        append(uint32_t(name.size()));
        if(!name.empty()) key.append(name);
    }
    if(faces.empty()) return boundClothRear(s);
    fs::path directory;
    try {
        directory=fs::path(root)/("cloth-v1-"+std::to_string(clothFingerprint(key)));
    } catch(const fs::filesystem_error&) { return boundClothRear(s); }
    const auto path=directory/"bounds.bin";
    std::string values(faces.size(),'\0');
    std::error_code ec;
    if(fs::file_size(path,ec)==key.size()+values.size()+sizeof(uint64_t) && !ec) {
        std::ifstream in(path,std::ios::binary);
        std::string saved(key.size(),'\0');
        uint64_t checksum=0;
        if(in.read(saved.data(),saved.size()) && saved==key &&
           in.read(values.data(),values.size()) &&
           in.read(reinterpret_cast<char*>(&checksum),sizeof(checksum)) &&
           checksum==clothFingerprint(values) &&
           std::all_of(values.begin(),values.end(),[](unsigned char c){return c<=31;})) {
            s.clothRearMM.assign(s.primitives.size(),0);
            for(size_t i=0;i<faces.size();++i) s.clothRearMM[faces[i]]=uint8_t(values[i]);
            s.clothRearCacheHit=true;
            return;
        }
    }
    boundClothRear(s);
    if(s.clothRearMM.empty()) return;
    for(size_t i=0;i<faces.size();++i) values[i]=char(s.clothRearMM[faces[i]]);
    const auto checksum=clothFingerprint(values);
    // Only the process that creates the leaf may publish. A reader racing
    // an incomplete write simply recomputes. Invalid entries stay untouched.
    if(!fs::create_directories(directory,ec)) return;
    std::ofstream file(path,std::ios::binary);
    file.write(key.data(),key.size());
    file.write(values.data(),values.size());
    file.write(reinterpret_cast<const char*>(&checksum),sizeof(checksum));
}
}
