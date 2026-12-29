#pragma once
#include <array>
#include <future>
#include <mutex>
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

// Private, local, disposable driver data. Never import untrusted blobs.
// The checksum catches incomplete writes and corruption, not tampering.
namespace rt::pso {
namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;
inline double elapsed(Clock::time_point t) {
    return std::chrono::duration<double,std::milli>(Clock::now()-t).count();
}
inline uint64_t hash(const void* bytes,size_t n,uint64_t state=14695981039346656037ull) {
    auto p=static_cast<const unsigned char*>(bytes);
    // Include the field length so adjacent modules cannot alias by
    // shifting the boundary. memcpy also supports unaligned bytecode.
    state=(state^n)*1099511628211ull;
    while(n>=8) {
        uint64_t word;
        std::memcpy(&word,p,8);
        state=(state^word)*1099511628211ull;
        state^=state>>32;
        n-=8;
        p+=8;
    }
    for(size_t i=0;i<n;i++) state=(state^p[i])*1099511628211ull;
    return state;
}
struct Options {
    bool enabled=true;
    const char* directory=nullptr;
    bool active() const { return enabled && directory && *directory; }
};
struct Entry {
    static constexpr size_t limit=64u<<20;
    size_t maxBytes=limit;
    uint64_t key=14695981039346656037ull;
    fs::path path;
    const char* status="disabled";
    size_t bytes=0;
    void add(const void* p,size_t n) { key=hash(p,n,key); }
    void word(uint64_t value) { add(&value,sizeof(value)); }
    using Header=std::array<uint64_t,4>;
    static constexpr uint64_t magic=0x31524f54534f5350ull;
    std::vector<unsigned char> read(const Options& options,const char* prefix) {
        if(!options.active()) return {};
        try {
            const fs::path dir(options.directory);
            path=dir/(std::string(prefix)+"-"+std::to_string(key)+".bin");
            status="miss";
            std::ifstream in(path,std::ios::binary);
            if(!in) return {};
            status="invalid";
            Header h{};
            if(!in.read(reinterpret_cast<char*>(h.data()),sizeof(h)) ||
               h[0]!=magic || h[1]!=key || !h[2] || h[2]>maxBytes ||
               fs::file_size(path)!=sizeof(h)+h[2]) return {};
            std::vector<unsigned char> blob(size_t(h[2]),0);
            if(!in.read(reinterpret_cast<char*>(blob.data()),blob.size()) ||
               hash(blob.data(),blob.size())!=h[3]) return {};
            status="seeded";
            bytes=blob.size();
            return blob;
        } catch(...) { status="unavailable"; return {}; }
    }
    // Own a snapshot before the caller unmaps GPU staging memory. Limit the
    // outstanding work to one blob; process shutdown joins the last writer.
    void writeAsync(const void* p,size_t n) {
        if(path.empty() || !n || n>maxBytes) return;
        static std::mutex lock;
        static std::future<void> last;
        try {
            std::lock_guard<std::mutex> guard(lock);
            if(last.valid()) last.get();
            auto data=static_cast<const unsigned char*>(p);
            last=std::async(std::launch::async,[entry=*this,buf=std::vector<unsigned char>(data,data+n)]() mutable {
                entry.write(buf.data(),buf.size());
            });
            bytes=n;
        } catch(...) { write(p,n); }
    }
    void write(const void* p,size_t n) {
        if(path.empty() || !n || n>maxBytes) return;
        fs::path temp;
        try {
            fs::create_directories(path.parent_path());
            temp=path;
            temp+="."+std::to_string(Clock::now().time_since_epoch().count())+".tmp";
            Header h{magic,key,n,hash(p,n)};
            std::ofstream out(temp,std::ios::binary|std::ios::trunc);
            out.write(reinterpret_cast<const char*>(h.data()),sizeof(h));
            out.write(static_cast<const char*>(p),n);
            out.close();
            if(out) {
                fs::rename(temp,path);
                bytes=n;
                return;
            }
        } catch(...) {}
        status="write_failed";
        std::error_code ec;
        if(!temp.empty()) fs::remove(temp,ec);
    }
};
}
