#pragma once
#include "rt.hpp"
#include <future>

namespace rt {
// One bounded worker owns all image storage until the upload thread joins.
// Geometry preparation can use material IDs, but cannot sample these maps.
class SceneUpload {
    std::future<std::vector<TextureImage>> pending;
public:
    void load(Scene& scene,const std::string& file,bool pipeline) {
        std::vector<std::string> paths;
        scene.load(file,pipeline ? &paths : nullptr);
        if(!paths.empty()) pending=std::async(std::launch::async,[files=std::move(paths)] {
            std::vector<TextureImage> images;
            images.reserve(files.size());
            for(const auto& path:files) images.push_back(Scene::readAlbedo(path));
            return images;
        });
    }
    void finish(Scene& scene) {
        if(pending.valid()) scene.materialAlbedoMaps=pending.get();
    }
};
}
