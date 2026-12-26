#pragma once
#include "rt.hpp"

namespace rt {

// Absolute origins. Translation leaves face bases, areas and material data intact.
// The caller owns the scene and must not edit it directly while this index is live.
struct Placement { uint32_t primitive; Vec origin; };
// A conservative interval on each absolute origin coordinate.
struct MotionRange { uint32_t primitive; Box origins; };
enum class MotionPolicy { Rebuild, Full, Sparse, Adaptive, Swept };
struct MotionStats {
    size_t changed=0,visited=0,leafBounds=0,primitiveBounds=0,rewritten=0,packets=0;
    bool rebuilt=false,fullPass=false;
    double areaRatio=1;
};

class BvhMotion {
public:
    explicit BvhMotion(Scene&,MotionPolicy,double maxAreaRatio=1.25,std::vector<MotionRange> ranges={});
    // Nonzero entries indicate a leaf whose geometry may change. Swept
    // bounds and tree order remain fixed for the lifetime of the index.
    const uint32_t* movingPrimitives() const {
        return policy==MotionPolicy::Swept ? primitiveEdge.data() : nullptr;
    }
    BvhMotion(const BvhMotion&)=delete;
    BvhMotion& operator=(const BvhMotion&)=delete;
    // Strictly increasing primitive IDs. Invalid placements are rejected before
    // altering any geometry. Call between frames, never during traversal.
    MotionStats apply(const std::vector<Placement>&);
    size_t indexBytes() const;
private:
    Scene& scene;
    MotionPolicy policy;
    uint64_t revision=0;
    double threshold,baseArea=0,currentArea=0;
    // An edge packs a parent node ID and its 3-bit child slot.
    // Swept mode reuses the primitive map for 1-based range offsets.
    std::vector<uint32_t> primitiveEdge,parentEdge;
    std::vector<MotionRange> ranges;
    std::vector<uint8_t> depth,dirty;
    std::array<std::vector<uint32_t>,64> pending;
    int deepest=-1;
    void index();
    void buildEnvelope();
    void mark(uint32_t edge);
    void updateLeaf(uint32_t node,int lane,MotionStats&);
    void sparsePass(MotionStats&);
    void fullPass(MotionStats&);
};
} // namespace rt
