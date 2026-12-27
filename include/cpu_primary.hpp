#pragma once

#include "rt.hpp"

#include <cstdint>
#include <cstddef>
#include <string>
#include <vector>

namespace rt {

struct CpuPrimaryPixel {
    int primitive=-1;
    Vec point{},normal{};
    bool ambiguous=false;
    bool edgeAmbiguous=false;
    bool sharedEdgeAmbiguous=false;
};

struct CpuPrimaryRegion { int x=0,y=0,width=0,height=0; };

struct CpuPrimaryBuffer {
    int x0=0,y0=0,width=0,height=0;
    std::vector<CpuPrimaryPixel> pixels;
    uint64_t sphereFallbackPixels=0;
    uint64_t edgeAmbiguousPixels=0;
    uint64_t sharedEdgeAmbiguousPixels=0;
    uint64_t bvhNodesVisited=0;
    uint64_t geometryPrimitivesScanned=0;
    size_t candidateBytes=0;
    size_t peakScratchBytes=0;
};

// Returns false when the scene or camera needs a full-BVH primary path.
bool buildCpuPrimaryBuffer(const Scene&,CpuPrimaryBuffer&,bool preflight=true,
                           std::string* reason=nullptr,const CpuPrimaryRegion* region=nullptr,
                           bool identifySharedEdges=true,double sampleX=.5,double sampleY=.5,
                           size_t maxProjectedPrimitives=0);

// Intersect the selected primitive for this exact ray and construct the
// surface payload expected by trace(). A false return requests a full-BVH fallback.
bool intersectCpuPrimaryCandidate(const Scene&,const Ray&,int primitive,Hit&);

} // namespace rt
