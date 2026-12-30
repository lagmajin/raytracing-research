#pragma once
#include "rt.hpp"
#include "studio_snapshot.hpp"
#include <future>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include "studio_storage.hpp"

namespace rt {
// Wall times can overlap (device creation and scene loading in particular).
struct StartupStage {
    using Clock=std::chrono::steady_clock;
    const char* name;
    Clock::time_point start=Clock::now();
    void finish() {
        if(name && std::getenv("RT_STARTUP_PROFILE"))
            std::fprintf(stderr,"startup_%s_ms=%.3f\n",name,
                std::chrono::duration<double,std::milli>(Clock::now()-start).count());
        name=nullptr;
    }
    ~StartupStage() { finish(); }
};
inline std::array<float,6> fiberBounds(const float* p,const float* u,const float* v) {
    double r=std::hypot(double(u[0]),double(u[1]),double(u[2]));
    double len2=double(v[0])*v[0]+double(v[1])*v[1]+double(v[2])*v[2];
    static const bool tight=std::getenv("RT_STUDIO_TIGHT")!=nullptr;
    std::array<float,6> box;
    // Preserve the old rounding and traversal order when the experiment is off.
    if(!tight && !std::getenv("RT_STUDIO_PADDED")) {
        float pad=std::sqrt(u[0]*u[0]+u[1]*u[1]+u[2]*u[2])+1e-6f;
        for(int k=0;k<3;++k) {
            box[k]=std::min(p[k],p[k]+v[k])-pad;
            box[k+3]=std::max(p[k],p[k]+v[k])+pad;
        }
        return box;
    }
    for(int k=0;k<3;++k) {
        // Support of a circular cap projected on coordinate axis k.
        double extent=tight && len2>0 ? r*std::sqrt(std::max(0.,1.-double(v[k])*v[k]/len2)) : r;
        float pad=float(extent)+1e-6f+4*std::numeric_limits<float>::epsilon()*(std::abs(p[k])+std::abs(v[k]));
        box[k]=std::min(p[k],p[k]+v[k])-pad;
        box[k+3]=std::max(p[k],p[k]+v[k])+pad;
    }
    return box;
}
// Decode into fixed slots so parallel completion never renumbers textures.
// Geometry preparation can use material IDs, but cannot sample these maps.
// Stream the driver-independent packed shader records into host-visible
// GPU staging in chunks. The caller keeps both spans alive until get().
inline std::future<void> streamRecords(const char* tag,void* dst,const void* source,size_t bytes) {
    return std::async(std::launch::async,[=] {
        StudioSnapshot cache;
        pso::Options opt{true,std::getenv("RT_STUDIO_STREAM")};
        auto src=static_cast<const unsigned char*>(source);
        bool hit=false;
#ifdef _WIN32
        if(opt.active() && bytes && bytes<=(size_t(1)<<30)) {
            cache.entry.maxBytes=bytes;
            cache.entry.add(source,bytes);
            hit=cache.map(opt,tag,true) && cache.length==bytes;
            if(hit) src=cache.payload;
        }
#endif
        if(hit && std::getenv("RT_STUDIO_DSTORAGE")) {
            if(studioStorage(cache.entry.path,dst,bytes)) {
                std::cerr<<"studio_stream=directstorage bytes="<<bytes<<"\n";
                return;
            }
            std::cerr<<"studio_stream=directstorage_fallback\n";
        }
        constexpr size_t chunk=4u<<20;
        for(size_t i=0;i<bytes;i+=chunk)
            std::memcpy(static_cast<unsigned char*>(dst)+i,src+i,std::min(chunk,bytes-i));
        if(!hit && !cache.entry.path.empty()) cache.entry.write(source,bytes);
        std::cerr<<"studio_stream="<<(hit?"mapped":"source")<<" bytes="<<bytes<<"\n";
    });
}
// Cache only the deterministic first packing pass, before adjacency and sorting.
struct PackedRecords {
    StudioSnapshot file;
    bool hit=false;
    template<class T> void read(const Scene& scene,const char* tag,uint64_t flags,
                                std::vector<T>& records,size_t count) {
#ifdef _WIN32
        pso::Options opt{true,std::getenv("RT_PACKED_CACHE")};
        if(!opt.active() || !count || count>(1ull<<30)/sizeof(T)) return;
        auto& e=file.entry;
        e.maxBytes=count*sizeof(T);
        e.word(flags);
        e.word(sizeof(T));
        // Do not hash trailing padding after hasNormals (unstable across loads).
        static_assert(sizeof(Vec)==24 && offsetof(Primitive,hasNormals)==208);
        for(const auto& p:scene.primitives)
            e.add(&p,offsetof(Primitive,hasNormals)+sizeof(bool));
        for(auto& m:scene.materials) { e.word(uint64_t(m.kind)); e.word(m.detail); }
        if(file.map(opt,tag) && file.length==e.maxBytes) {
            records.resize(count);
            std::memcpy(records.data(),file.payload,file.length);
            hit=true;
        }
        std::cerr<<"packed_hit="<<hit<<" bytes="<<e.maxBytes<<"\n";
#endif
    }
    template<class T> void save(const std::vector<T>& records) {
        if(!hit && !file.entry.path.empty() && records.size()*sizeof(T)==file.entry.maxBytes)
            file.entry.write(records.data(),file.entry.maxBytes);
    }
};
class SceneUpload {
    std::future<std::vector<TextureImage>> pending;
public:
    void load(Scene& scene,const std::string& file,bool pipeline) {
        StartupStage stage{"scene"};
        if((pipeline || std::getenv("RT_GPU_BINARY")) && StudioSnapshot{}.load(scene,file)) return;
        std::vector<std::string> paths;
        scene.load(file,pipeline ? &paths : nullptr);
        if(!paths.empty()) pending=std::async(std::launch::async,[files=std::move(paths)] {
            StartupStage stage{"textures"};
            std::vector<TextureImage> images(files.size());
            std::atomic<size_t> next{0};
            auto decode=[&] {
                for(size_t i; (i=next.fetch_add(1))<files.size();)
                    images[i]=Scene::readAlbedo(files[i]);
            };
            std::vector<std::future<void>> jobs;
            for(size_t i=1;i<std::min<size_t>(4,files.size());++i)
                jobs.push_back(std::async(std::launch::async,decode));
            decode();
            for(auto& job:jobs) job.get();
            return images;
        });
    }
    void finish(Scene& scene) {
        StartupStage stage{"texture_wait"};
        if(pending.valid()) scene.materialAlbedoMaps=pending.get();
    }
};
}
