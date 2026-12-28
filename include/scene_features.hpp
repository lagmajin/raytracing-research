#pragma once
#include "rt.hpp"

namespace rt {
// Conservative union over the material table (including unused slots).
// A false positive costs a branch. A false negative changes transport.
struct SceneFeatures {
    enum : uint32_t {
        Mirror=1, Glass=2, Gloss=4, FinishLayer=8, Detail=16,
        Photometry=32, TriangleLight=64, EnvironmentMap=128,
        Cutout=256, Medium=512, Unlit=1024
    };
    uint32_t flags=0;
    explicit SceneFeatures(const Scene& scene) {
        for(const auto& m:scene.materials) {
            if(m.kind==Kind::Mirror) flags|=Mirror;
            if(m.kind==Kind::Glass) flags|=Glass;
            if(m.kind==Kind::GGX) flags|=Gloss;
            if(m.kind==Kind::Unlit) flags|=Unlit;
            if(m.finish!=Finish::Plain || m.surfaceOptics) flags|=FinishLayer;
            if(m.detail || m.contact || m.geometricContact) flags|=Detail;
            if(m.photometryOffset!=UINT32_MAX) flags|=Photometry;
        }
        for(int id:scene.lights)
            if(scene.primitives.at(id).shape==Shape::Triangle) flags|=TriangleLight;
        if(!scene.envPixels.empty()) flags|=EnvironmentMap;
        if(!scene.opacityPixels.empty()) flags|=Cutout;
        if(scene.medium.enabled) flags|=Medium;
    }
    const char* uniformProfile() const {
        if(flags&(Cutout|Medium)) return "";
        if(flags&(EnvironmentMap|FinishLayer|Detail|Photometry)) return ".surface";
        return flags&(Mirror|Glass) ? ".plain" : ".opaque";
    }
};
}
