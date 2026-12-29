#pragma once
#include "rt.hpp"
#include "studio_snapshot.hpp"
#include <future>
#include <atomic>

namespace rt {
inline std::array<float,6> fiberBounds(const float* p,const float* u,const float* v) {
    float r=std::sqrt(u[0]*u[0]+u[1]*u[1]+u[2]*u[2])+1e-6f;
    std::array<float,6> box;
    for(int k=0;k<3;++k) {
        box[k]=std::min(p[k],p[k]+v[k])-r;
        box[k+3]=std::max(p[k],p[k]+v[k])+r;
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
        constexpr size_t chunk=4u<<20;
        for(size_t i=0;i<bytes;i+=chunk)
            std::memcpy(static_cast<unsigned char*>(dst)+i,src+i,std::min(chunk,bytes-i));
        if(!hit && !cache.entry.path.empty()) cache.entry.write(source,bytes);
        std::cerr<<"studio_stream="<<(hit?"mapped":"source")<<" bytes="<<bytes<<"\n";
    });
}
class SceneUpload {
    std::future<std::vector<TextureImage>> pending;
public:
    void load(Scene& scene,const std::string& file,bool pipeline) {
        if(pipeline && StudioSnapshot{}.load(scene,file)) return;
        std::vector<std::string> paths;
        scene.load(file,pipeline ? &paths : nullptr);
        if(!paths.empty()) pending=std::async(std::launch::async,[files=std::move(paths)] {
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
        if(pending.valid()) scene.materialAlbedoMaps=pending.get();
    }
};
}
