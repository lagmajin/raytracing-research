#pragma once
#include "cloth_walk.hpp"
#include "cloth_slots.hpp"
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

// Encode neighbors in cloth-local order. Code zero is a boundary,
// 1..254 represent signed distances 1..127, 255 escapes to an absolute
// 24-bit index. The 64 MiB geometry key bounds the local face count.
inline void appendClothEdges(std::string& bytes,const Scene& s,const std::vector<size_t>& faces) {
    ClothSlots local(s.clothEdges.empty() ? 0 : s.primitives.size());
    if(!s.clothEdges.empty())
        for(size_t i=0;i<faces.size();++i) local.set(faces[i],uint32_t(i));
    for(size_t i=0;i<faces.size();++i) {
        const auto& p=s.primitives[faces[i]];
        if(p.shape!=Shape::Triangle || s.materials[p.material].detail!=18) continue;
        auto edge=s.clothEdges.find(int(faces[i]));
        for(int k=0;k<3;++k) {
            int id=edge==s.clothEdges.end() ? 0 : edge->second[k];
            if(!id) { bytes.push_back(0); continue; }
            uint32_t j=local.at(id-1);
            int delta=int(j)-int(i);
            if(std::abs(delta)<=127) bytes.push_back(char(delta>0 ? 2*delta : -2*delta-1));
            else {
                bytes.push_back(char(255));
                for(unsigned shift:{0u,8u,16u}) bytes.push_back(char((j>>shift)&255));
            }
        }
    }
}

inline bool restoreClothEdges(Scene& s,const std::vector<size_t>& faces,std::string_view bytes) {
    decltype(s.clothEdges) edges;
    edges.reserve(faces.size());
    for(size_t i=0;i<faces.size();++i) {
        int id=int(faces[i]);
        const auto& p=s.primitives[id];
        if(p.shape!=Shape::Triangle || s.materials[p.material].detail!=18) continue;
        for(int k=0;k<3;++k) {
            if(bytes.empty()) return false;
            int code=uint8_t(bytes.front());
            bytes.remove_prefix(1);
            if(!code) continue;
            int j=int(i)+(code%2 ? -(code+1)/2 : code/2);
            if(code==255) {
                if(bytes.size()<3) return false;
                j=uint8_t(bytes[0])|(uint8_t(bytes[1])<<8)|(uint8_t(bytes[2])<<16);
                bytes.remove_prefix(3);
            }
            if(j<0 || size_t(j)>=faces.size() || size_t(j)==i) return false;
            int other=int(faces[j]);
            if(s.primitives[other].material!=p.material || !sameClothObject(s,id,other)) return false;
            edges[id][k]=other+1;
        }
    }
    if(!bytes.empty()) return false;
    for(const auto& [id,neighbors]:edges) for(int neighbor:neighbors) if(neighbor) {
        auto reverse=edges.find(neighbor-1);
        if(reverse==edges.end() || std::find(reverse->second.begin(),reverse->second.end(),id+1)==reverse->second.end())
            return false;
    }
    s.clothEdges.swap(edges);
    return true;
}

// Only use this sidecar after the parent geometry and adjacency have
// been verified or freshly published. Bump its version on policy changes.
// IDs are in first triangle order in the verified key, independent of
// unrelated materials appended to the scene. Store limit-48 in one byte.
inline void cacheWalkLimits(Scene& s,const std::filesystem::path& parent,
                            const std::vector<size_t>& ids,uint64_t fingerprint) {
    if(ids.empty()) return;
    namespace fs=std::filesystem;
    // Geometry is independent of diffusion distance. Keep the original
    // sidecar for defaults and verify the exact ordered profile otherwise.
    std::string profile;
    // Cache the effective budget width, independent of the chart orientation.
    auto width=[&](size_t i) {
        const auto& m=s.materials[i];
        return clothBudgetWidth(m);
    };
    if(std::any_of(ids.begin(),ids.end(),[&](size_t i){return width(i)!=2000;})) {
        for(size_t i:ids) {
            auto sigma=width(i);
            profile.push_back(char(sigma&255));
            profile.push_back(char(sigma>>8));
        }
    }
    const auto directory=parent/(profile.empty() ? "walk-v1" :
        "walk-v1-"+std::to_string(clothFingerprint(profile)));
    const auto path=directory/"limits.bin";
    std::error_code ec;
    std::string data(ids.size(),'\0');
    if(s.clothRearCacheHit && fs::file_size(path,ec)==profile.size()+data.size()+sizeof(uint64_t)) {
        std::ifstream in(path,std::ios::binary);
        uint64_t check=0;
        std::string saved(profile.size(),'\0');
        if(in.read(saved.data(),saved.size()) && saved==profile &&
           in.read(data.data(),data.size()) && in.read(reinterpret_cast<char*>(&check),sizeof(check)) &&
           check==(clothFingerprint(data)^fingerprint) &&
           std::all_of(data.begin(),data.end(),[](unsigned char v){return v<=208;})) {
            s.clothWalkByMaterial.assign(s.materials.size(),48);
            s.clothWalkEdges=48;
            for(size_t i=0;i<ids.size();++i) {
                unsigned limit=48u+uint8_t(data[i]);
                s.clothWalkByMaterial[ids[i]]=limit;
                s.clothWalkEdges=std::max(s.clothWalkEdges,limit);
            }
            s.clothWalkCacheHit=true;
            return;
        }
    }
    if(s.clothRearCacheHit) resolveClothWalkLimits(s);
    if(!fs::create_directory(directory,ec)) return;
    for(size_t i=0;i<ids.size();++i) data[i]=char(s.clothWalkLimit(ids[i])-48);
    const auto check=clothFingerprint(data)^fingerprint;
    std::ofstream out(path,std::ios::binary);
    out.write(profile.data(),profile.size());
    out.write(data.data(),data.size());
    out.write(reinterpret_cast<const char*>(&check),sizeof(check));
}

inline void loadClothRear(Scene& s) {
    auto rebuild=[&] { boundClothRear(s); buildClothEdges(s); resolveClothWalkLimits(s); };
    namespace fs=std::filesystem;
    s.clothRearCacheHit=false;
#ifdef _MSC_VER
    char* raw=nullptr;
    size_t count=0;
    if(_dupenv_s(&raw,&count,"RT_CLOTH_CACHE")) return rebuild();
    std::unique_ptr<char,decltype(&std::free)> storage(raw,&std::free);
    const char* root=storage.get();
#else
    const char* root=std::getenv("RT_CLOTH_CACHE");
#endif
    if(!root || !*root) return rebuild();

    // Bump the format when eligibility, tolerance or quantization changes.
    // Use native scalar bytes; no struct padding, file timestamps or camera.
    std::string key="cloth-rear-v7";
    std::vector<size_t> faces;
    std::vector<size_t> walkIds;
    std::vector<bool> recorded(s.autoClothWalk ? s.materials.size() : 0);
    bool needsBounds=false;
    auto append=[&](auto value) {
        key.append(reinterpret_cast<const char*>(&value),sizeof(value));
    };
    for(size_t i=0;i<s.primitives.size();++i) {
        const auto& p=s.primitives[i];
        auto detail=s.materials[p.material].detail;
        if((detail!=15 && detail!=18) || p.shape==Shape::Sphere) continue;
        if(s.clothNormalMask[p.material] && (detail!=18 || p.shape!=Shape::Triangle)) continue;
        if(!s.clothNormalMask[p.material]) needsBounds=true;
        std::string_view name;
        if(!s.primitiveObjects.empty()) name=s.primitiveObjects[i];
        if(name.size()>65536 || key.size()>64*1024*1024) return rebuild();
        if(s.autoClothWalk && detail==18 && p.shape==Shape::Triangle && !recorded[p.material]) {
            walkIds.push_back(p.material);
            recorded[p.material]=true;
        }
        faces.push_back(i);
        append(uint32_t(p.shape)); append(p.material);
        // The fold cutoff changes adjacency. Keep legacy keys for default sheets.
        append(detail | (uint32_t(s.materials[p.material].clothFoldDegrees)<<8));
        for(Vec v:{p.p,p.u,p.v}) { append(v.x); append(v.y); append(v.z); }
        append(uint32_t(name.size()));
        if(!name.empty()) key.append(name);
    }
    if(faces.empty()) return rebuild();
    const auto fingerprint=clothFingerprint(key);
    fs::path directory;
    try {
        directory=fs::path(root)/("cloth-v7-"+std::to_string(fingerprint));
    } catch(const fs::filesystem_error&) { return rebuild(); }
    const auto path=directory/"bounds.bin";
    std::error_code ec;
    const auto length=fs::file_size(path,ec);
    const auto header=key.size()+sizeof(uint64_t);
    if(!ec && length>=header+faces.size() && length<=header+13*faces.size()) {
        std::ifstream in(path,std::ios::binary);
        std::string saved(key.size(),'\0'), values(size_t(length-header),'\0');
        uint64_t checksum=0;
        if(in.read(saved.data(),saved.size()) && saved==key &&
           in.read(values.data(),values.size()) &&
           in.read(reinterpret_cast<char*>(&checksum),sizeof(checksum)) &&
           checksum==clothFingerprint(values) &&
           std::all_of(values.begin(),values.begin()+faces.size(),[](unsigned char c){return c<=31;}) &&
           restoreClothEdges(s,faces,std::string_view(values).substr(faces.size()))) {
            if(needsBounds) {
                s.clothRearMM.assign(s.primitives.size(),0);
                for(size_t i=0;i<faces.size();++i) s.clothRearMM[faces[i]]=uint8_t(values[i]);
            }
            s.clothRearCacheHit=true;
            if(walkIds.empty()) resolveClothWalkLimits(s);
            else cacheWalkLimits(s,directory,walkIds,fingerprint);
            return;
        }
    }
    rebuild();
    if(needsBounds && s.clothRearMM.empty()) return;
    std::string values(faces.size(),'\0');
    if(needsBounds)
        for(size_t i=0;i<faces.size();++i) values[i]=char(s.clothRearMM[faces[i]]);
    appendClothEdges(values,s,faces);
    const auto checksum=clothFingerprint(values);
    // Only the process that creates the leaf may publish. A reader racing
    // an incomplete write simply recomputes. Invalid entries stay untouched.
    if(!fs::create_directories(directory,ec)) return;
    std::ofstream file(path,std::ios::binary);
    file.write(key.data(),key.size());
    file.write(values.data(),values.size());
    file.write(reinterpret_cast<const char*>(&checksum),sizeof(checksum));
    file.close();
    if(file) cacheWalkLimits(s,directory,walkIds,fingerprint);
}
}
