#pragma once
#include <array>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <vector>

// Native working cache for static scenes. Input identity excludes the
// camera line. Rebuild after changing external assets or renderer options.
namespace gi_file {
using Header=std::array<uint64_t,8>;
inline uint64_t digest(const void* data,size_t bytes,uint64_t h=14695981039346656037ull) {
    const auto* p=static_cast<const unsigned char*>(data);
    for(size_t i=0;i<bytes;++i) h=(h^p[i])*1099511628211ull;
    return h;
}
inline Header identity(const char* scene,uint64_t api,uint64_t w,uint64_t h,uint64_t faces,uint64_t paths) {
    std::ifstream in(scene,std::ios::binary);
    if(!in) throw std::runtime_error("Cannot identify GI scene");
    uint64_t key=14695981039346656037ull;
    std::string line;
    while(std::getline(in,line)) if(line.compare(0,7,"camera ")!=0) {
        key=digest(line.data(),line.size(),key);
        key=digest("\n",1,key);
    }
    if(!in.eof()) throw std::runtime_error("Cannot read GI scene");
    return {0x3145474148434752ull,api,w,h,faces,paths,key,0};
}
inline size_t bytes(size_t pixels) { return 64+48*pixels; }
inline std::vector<uint32_t> read(const char* name,Header expected) {
    std::ifstream in(name,std::ios::binary);
    Header got{};
    if(!in.read(reinterpret_cast<char*>(got.data()),sizeof(got)))
        throw std::runtime_error("Truncated GI header");
    expected.back()=got.back();
    if(got!=expected) throw std::runtime_error("Incompatible GI cache");
    const size_t n=got[2]*got[3];
    std::vector<uint32_t> data(bytes(n)/4);
    if(!in.read(reinterpret_cast<char*>(data.data()),bytes(n)) || in.peek()!=EOF ||
       digest(data.data(),bytes(n))!=got.back()) throw std::runtime_error("Damaged GI cache");
    // Endpoint indices are one-based and used to fetch geometry on GPU.
    for(size_t i=0;i<n;++i)
        if(data[16+4*(n+i)+3]>got[4]) throw std::runtime_error("Invalid GI endpoint");
    return data;
}
inline void write(const char* name,Header header,const void* data) {
    if(std::filesystem::path(name).extension()!=".rgi")
        throw std::runtime_error("Use a .rgi file for GI history");
    const size_t n=bytes(header[2]*header[3]);
    header.back()=digest(data,n);
    std::ofstream out(name,std::ios::binary);
    out.write(reinterpret_cast<const char*>(header.data()),sizeof(header));
    out.write(static_cast<const char*>(data),n);
    out.close();
    if(!out) throw std::runtime_error("Cannot save GI history");
}
}
