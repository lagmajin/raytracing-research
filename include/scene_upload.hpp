#pragma once
#include "rt.hpp"
#include "studio_snapshot.hpp"
#include <future>
#include <atomic>

namespace rt {
// Decode into fixed slots so parallel completion never renumbers textures.
// Geometry preparation can use material IDs, but cannot sample these maps.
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
