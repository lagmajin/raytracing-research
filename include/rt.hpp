#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <limits>
#ifdef RT_WITH_EMBREE
#include <memory>
#endif
#include <string>
#include <vector>
#include <unordered_map>
#include "environment_distribution.hpp"

namespace rt {
constexpr double pi = 3.14159265358979323846;
struct Vec {
    double x=0, y=0, z=0;
    double operator[](int i) const { return i==0 ? x : (i==1 ? y : z); }
};
inline Vec operator+(Vec a, Vec b) { return {a.x+b.x,a.y+b.y,a.z+b.z}; }
inline Vec operator-(Vec a, Vec b) { return {a.x-b.x,a.y-b.y,a.z-b.z}; }
inline Vec operator-(Vec a) { return {-a.x,-a.y,-a.z}; }
inline Vec operator*(Vec a, double b) { return {a.x*b,a.y*b,a.z*b}; }
inline Vec operator*(double b, Vec a) { return a*b; }
inline Vec operator*(Vec a, Vec b) { return {a.x*b.x,a.y*b.y,a.z*b.z}; }
inline Vec operator/(Vec a, double b) { return a*(1/b); }
inline double dot(Vec a, Vec b) { return a.x*b.x+a.y*b.y+a.z*b.z; }
inline Vec cross(Vec a, Vec b) { return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x}; }
inline double length(Vec a) { return std::sqrt(dot(a,a)); }
inline Vec unit(Vec a) { return a/length(a); }
inline double maxcomp(Vec a) { return std::max({a.x,a.y,a.z}); }
struct Ray { Vec o,d; double lo=1e-6, hi=std::numeric_limits<double>::infinity(); };
struct Box {
    Vec lo{INFINITY,INFINITY,INFINITY}, hi{-INFINITY,-INFINITY,-INFINITY};
    void add(Vec p);
    void add(const Box& b);
    bool hit(const Ray& r, double limit) const;
};
enum class Kind { Diffuse, Mirror, Glass, Light, GGX, Unlit };
enum class Finish : uint32_t { Plain, Varnish, Fabric, OpenPbrMetal=5 };
struct Material { Kind kind; Vec color; double ior=1.5, alpha=1, invLoss=0; std::array<double,8> coeff{}; bool reduced=false; double visible=0; std::array<double,2> uvScale{1,1},uvOffset{0,0}; int albedoMap=-1; uint32_t spectralColumn=UINT32_MAX,photometryOffset=UINT32_MAX; Finish finish=Finish::Plain; bool surfaceOptics=false; uint32_t detail=0; bool contact=false, geometricContact=false; uint16_t clothSigmaUm=2000, clothCrossSigmaUm=2000; bool clothUvAxes=false; uint8_t clothFoldDegrees=0, clothTurnDegrees=0; bool clothFollowFrame=false, clothPairedAlbedo=false, strand=false; };
// Use row offsets so the inline DXR path needs no stride parameter.
struct SpectralStep { Vec ratio; uint32_t next; };
struct SpectralPair { Vec first,second; };
struct SpectralTable {
    std::vector<SpectralStep> steps;
    // A pair stores two absolute XYZ responses for each count vector.
    // Entry zero is the unobstructed illuminant, before any reflections.
    std::vector<SpectralPair> responses;
    size_t secondWavelengths=0;
    int maxDepth=0;
    size_t wavelengths=0, states=0, columns=0;
    double buildMs=0;
    std::string jsonFields() const;
};
enum class Shape { Sphere, Quad, Triangle };
struct FaceData {
    Vec cr,normal;
    double uu,uv,vv,det;
};
// Two cache lines in leaf order. Keep UVs and shading normals cold.
struct alignas(64) LeafFace {
    Vec p,cr;
    double uu,uv;
    Vec u,v;
    double vv,det;
};
static_assert(sizeof(LeafFace)==128);
struct LeafMask {
    uint64_t bits=~uint64_t(0);
    float sx=0,sy=0,tx=0,ty=0;
};
struct LeafKey { int id; Shape shape; };
// Five 16-byte blocks including the key. Recompute plane and Gram terms on demand.
struct alignas(16) LeanLeaf {
    int id;
    Shape shape;
    Vec p,u,v;
};
static_assert(sizeof(LeanLeaf)==80);
struct Primitive {
    Shape shape; int material=0; Vec p,u,v; double radius=0;
    std::array<double,2> uv0{0,0},uvU{1,0},uvV{0,1};
    Vec normal0{},normalU{},normalV{}; bool hasNormals=false;
    std::array<double,2> texcoordAt(Vec point,Vec normal) const;
    Vec shadingNormalAt(Vec point,Vec geometricNormal) const;
    Vec mappedNormalAt(Vec point,Vec shadingNormal,Vec tangentSample) const;
    Box bounds() const;
    Vec center() const;
    double area() const;
    Vec sampleArea(double r1,double r2) const;
    bool intersect(const Ray& ray, double& t, Vec& normal) const;
    bool intersectFace(const Ray&,double&,Vec&,const FaceData*) const;
};
struct alignas(32) Sphere4 {
    double x[4]{},y[4]{},z[4]{},r2[4]{};
};
// FP64 four lanes. Returns possible hits in filter mode, actual hits otherwise.
unsigned sphereMask(const Sphere4&,const Ray&,double,bool,double,double*,unsigned*);
enum class HitAttributes { Full, Path };
struct Hit { double t=INFINITY; Vec p,n; int primitive=-1; std::array<double,2> uv{}; };
#ifdef RT_WITH_EMBREE
enum class EmitterPolicy { All, Split, Plane };
struct RayStream {
    std::vector<Ray> primary, indirect, shadow;
};
#endif
struct Stats {
    // Populated only while recording dependencies for a fixed swept BVH.
    // This is local to one worker and is reset at each pixel.
    const uint32_t* movingPrimitives=nullptr;
    bool touchedMoving=false;
    void tested(int id) {
        if(movingPrimitives && movingPrimitives[id]) touchedMoving=true;
    }
    uint64_t sobolPackets=0,sobolUsedLanes=0;
#ifdef RT_WITH_EMBREE
    RayStream* stream=nullptr;
    std::vector<int>* leafVisits=nullptr;
    uint64_t cameraPackets=0,shadowPackets=0,shadowScalarFallbackCalls=0,shadowScalarFallbackRays=0,refineFallbacks=0;
#endif
    uint64_t branchQueries=0,branchRejected=0;
    uint64_t maskQueries=0,maskRejected=0;
    uint64_t tileReuse=0, tileLeak=0, tileDark=0;
    uint64_t primary=0, bounce=0, shadow=0, shadowSkipped=0, boxTests=0, primitiveTests=0;
    uint64_t deferredHits=0,resolvedHits=0,resolvedUVs=0;
    uint64_t primaryQuads=0,quadNodes=0,quadBoxes=0,quadSaved=0,quadBypass=0,prefetchIssued=0,prefetchSkipped=0;
    uint64_t packedVisits=0,packedGroups=0,prunedEntries=0;
    uint64_t intervalMasks=0,intervalFallback=0,singleQueries=0;
    uint64_t faceInside=0,faceOutside=0,faceDivided=0;
    uint64_t certified=0;
    uint64_t spherePackets=0,sphereLanes=0,sphereCandidates=0,sphereFallbacks=0;
    uint64_t gridCells=0,gridJumps=0;
    uint64_t mediumSegments=0, mediumScatters=0;
    uint64_t boundedSkipped=0;
    uint64_t budgetSkipped=0;
    uint64_t rouletteTests=0, rouletteSkipped=0;
    uint64_t pathRouletteTests=0, pathRouletteKilled=0, guideLightEvaluations=0;
    double omittedBound=0;
    uint64_t lightWeightEvaluations=0;
    void accumulate(const Stats& b) {
        sobolPackets+=b.sobolPackets;
        sobolUsedLanes+=b.sobolUsedLanes;
#ifdef RT_WITH_EMBREE
        cameraPackets+=b.cameraPackets;
        shadowPackets+=b.shadowPackets;
        shadowScalarFallbackCalls+=b.shadowScalarFallbackCalls;
        shadowScalarFallbackRays+=b.shadowScalarFallbackRays;
        refineFallbacks+=b.refineFallbacks;
#endif
        primary+=b.primary;
        bounce+=b.bounce;
        shadow+=b.shadow;
        shadowSkipped+=b.shadowSkipped;
        tileReuse+=b.tileReuse; tileLeak+=b.tileLeak; tileDark+=b.tileDark;
        boxTests+=b.boxTests;
        branchQueries+=b.branchQueries; branchRejected+=b.branchRejected;
        maskQueries+=b.maskQueries; maskRejected+=b.maskRejected;
        primitiveTests+=b.primitiveTests;
        deferredHits+=b.deferredHits;
        resolvedHits+=b.resolvedHits;
        resolvedUVs+=b.resolvedUVs;
        primaryQuads+=b.primaryQuads; quadNodes+=b.quadNodes; quadBoxes+=b.quadBoxes;
        prefetchIssued+=b.prefetchIssued; prefetchSkipped+=b.prefetchSkipped;
        quadSaved+=b.quadSaved; quadBypass+=b.quadBypass;
        packedVisits+=b.packedVisits;
        packedGroups+=b.packedGroups;
        prunedEntries+=b.prunedEntries;
        intervalMasks+=b.intervalMasks;
        intervalFallback+=b.intervalFallback;
        singleQueries+=b.singleQueries;
        faceInside+=b.faceInside;
        faceOutside+=b.faceOutside;
        faceDivided+=b.faceDivided;
        certified+=b.certified;
        spherePackets+=b.spherePackets;
        sphereLanes+=b.sphereLanes;
        sphereCandidates+=b.sphereCandidates;
        sphereFallbacks+=b.sphereFallbacks;
        gridCells+=b.gridCells;
        gridJumps+=b.gridJumps;
        mediumSegments+=b.mediumSegments;
        mediumScatters+=b.mediumScatters;
        boundedSkipped+=b.boundedSkipped;
        budgetSkipped+=b.budgetSkipped;
        rouletteTests+=b.rouletteTests;
        rouletteSkipped+=b.rouletteSkipped;
        pathRouletteTests+=b.pathRouletteTests;
        pathRouletteKilled+=b.pathRouletteKilled;
        guideLightEvaluations+=b.guideLightEvaluations;
        omittedBound+=b.omittedBound;
        lightWeightEvaluations+=b.lightWeightEvaluations;
    }
};
enum class LightSampling { Uniform, Power, Spatial, Tree, Grid };
struct LightBranch {
    Vec center{},normal{};
    double power=0,radius2=0;
    int left=0,right=0,split=0,index=-1;
};
struct LightInfo { Vec center, normal; double power=0; };
struct LightGeometry { Vec areaVector; double area=0; };
struct Medium {
    bool enabled=false;
    double absorption=0, scattering=0, g=0;
    Vec lo,hi;
    double extinction() const { return absorption+scattering; }
    bool segment(const Ray& ray,double limit,double& enter,double& exit) const;
    std::vector<float> density; // 33^3 nodes, x fastest
    std::array<std::vector<unsigned char>,6> occupied;
    int emptyBricks=-1;
    void buildGrid(bool hierarchy,bool automatic=false);
    // Integrate density over [a,b]; on reaching target return absolute ray t via event.
    double integrate(const Ray& ray,double a,double b,double target,double& event,Stats* stats=nullptr) const;
    double transmittance(const Ray& ray,double limit,Stats* stats=nullptr) const;
};
struct BvhBuildOptions {
    int leafSize=4, sweepLimit=0;
    double traversalCost=0;
    bool cacheGeometry=false,longestAxis=false;
    double packCost=-1;  // negative disables area-based wide-node packing
    bool sparseBins=false,streamPack=false;
};
struct BvhBuildStats {
    uint64_t boundsEvaluations=0, scratchBytes=0;
    uint64_t binCandidates=0, pairCuts=0, packPlanBytes=0, packTransitions=0;
    int sweepNodes=0, leaves=0, maxLeaf=0;
    int packStack=0;
    bool packFallback=false;
};
struct Node { Box box; int left=-1,right=-1,begin=0,end=0; };
// Float planes are read in aligned groups of four. Interval AVX uses loadu.
#ifdef RT_BVH_DENSE_NODES
template<class T> struct alignas(sizeof(T)*4) Packed8 {
#else
template<class T> struct alignas(32) Packed8 {
#endif
    T lo[3][8]{},hi[3][8]{};
    int child[8]{},count=0;
    uint32_t cutLanes=0; // Internal children with substantial diagonal trimming.
    uint32_t cut=0; // One-based optional diagonal slab index, in alignment padding.
};
struct alignas(32) BranchSlab {
    float lo[8]{},hi[8]{};
};
static_assert(sizeof(BranchSlab)==64);
using Node8=Packed8<double>;
using Small8=Packed8<float>;
#ifdef RT_BVH_DENSE_NODES
static_assert(sizeof(Small8)==240 && alignof(Small8)==16);
#else
static_assert(sizeof(Small8)==256);
#endif
// Six byte planes, each relative to a per-axis grid. Keep child IDs exact.
struct alignas(64) Grid8 {
    uint8_t plane[6][8]{};
    float base[3]{},step[3]{};
    int child[8]{},count=0;
    Small8 expand() const;
};
static_assert(sizeof(Grid8)==128);
struct GridView {
    const std::vector<Grid8>& nodes;
    Small8 operator[](size_t i) const { return nodes[i].expand(); }
};
// Two four-child blocks, with all six bound planes adjacent per block.
struct alignas(32) Tiled8 {
    struct alignas(32) Block { float lo[3][4]{},hi[3][4]{}; } block[2];
    int child[8]{},count=0;
};
template<class T> inline const T* boundLo(const Packed8<T>& n,int a,int j) { return n.lo[a]+j; }
template<class T> inline const T* boundHi(const Packed8<T>& n,int a,int j) { return n.hi[a]+j; }
inline const float* boundLo(const Tiled8& n,int a,int j) { return n.block[j/4].lo[a]+j%4; }
inline const float* boundHi(const Tiled8& n,int a,int j) { return n.block[j/4].hi[a]+j%4; }
// Guarded for finite compact bounds, positive normal ray intervals.
unsigned mask8Inv(const Small8&,const Ray&,Vec inv,double,double*);
unsigned mask8Inv(const Tiled8&,const Ray&,Vec inv,double,double*);
unsigned mask8Avx(const Tiled8&,const Ray&,double,double*);
unsigned mask8Avx(const Small8&,const Ray&,double,double*);
unsigned mask8Avx(const Node8&,const Ray&,double,double*);
struct QuantizedNode {
    uint16_t lo[3],hi[3];
    int32_t left=-1,right=-1,begin=0,end=0;
};
// Conservative XZ occupancy for rays to a horizontal plane of emitters.
// If the bounds or the emitters do not qualify, the table stays empty.
struct ClearSegments {
    static constexpr int side=128;
    std::array<double,8> data{}; // lo.xz, hi.xz, floor, top, scale.xz
    std::vector<uint32_t> prefix;
    bool audit=false;
    void build(const struct Scene&);
    bool clear(Vec origin,Vec target,double distance) const;
};
struct TextureImage { int width=0,height=0; std::vector<Vec> pixels; std::vector<std::vector<Vec>> mips; std::vector<std::array<int,2>> mipSize; };
struct Scene {
#ifdef RT_WITH_EMBREE
    std::shared_ptr<struct EmbreeScene> embree;
    void buildEmbree(bool refine=false, bool robust=false, EmitterPolicy policy=EmitterPolicy::All,
                     bool sphereBvh=false,double spherePad=0);
    bool intersectEmbree(const Ray&, Hit&, Stats&, bool any, bool toLight=false) const;
    // Outputs use primitive=-1 for misses; shadow hits carry only a nonnegative marker.
    void queryBatch(const Ray*,Hit*,size_t count,unsigned width,bool coherent,bool toLight,Stats&) const;
    bool nativePacket(unsigned width) const;
    // Only for a segment ending at a sampled area light, not generic visibility.
    bool occludedToEmitter(const Ray& ray,Hit& h,Stats& st,bool brute=false,
                           HitAttributes attributes=HitAttributes::Full) const {
        if(!brute && embree && opacityPixels.empty()) return intersectEmbree(ray,h,st,true,true);
        return intersect(ray,h,st,brute,true,attributes);
    }
#endif
    int width=64,height=64;
    Vec eye,target,up; double fov=40;
    double aperture=0, focusDistance=0; int apertureBlades=0; double pupilShift=0, spherical=0;
    Vec envColor;
    std::vector<Vec> envPixels;
    int envWidth=0, envHeight=0;
    double envScale=1;
    std::vector<Vec> albedoPixels;
    int albedoWidth=0,albedoHeight=0;
    Vec sampleAlbedo(double u,double v) const;
    Vec sampleAlbedo(int map,double u,double v,double lod=0) const;
    Vec sampleAlbedoStochastic(int map,double u,double v,double lod,double levelSample,double xSample,double ySample) const;
    double albedoLod(int map,const Primitive& primitive,const Material& material,double coneRadius) const;
    std::vector<std::vector<Vec>> albedoMips;
    std::vector<std::array<int,2>> albedoMipSize;
    std::vector<TextureImage> materialAlbedoMaps;
    std::vector<Vec> normalPixels;
    int normalWidth=0,normalHeight=0;
    Vec sampleNormal(double u,double v) const;
    Vec sampleNormalStochastic(double u,double v,double xSample,double ySample) const;
    std::vector<float> opacityPixels;
    int opacityWidth=0,opacityHeight=0;
    double opacityThreshold=.35;
    double sampleOpacity(double u,double v) const;
    std::vector<Material> materials;
    std::vector<std::string> materialNames;
    SpectralTable spectral;
    void prepareSpectral(const std::string& path,int maxDepth,const std::string& secondPath={});
    Medium medium;
    std::vector<Primitive> primitives;
    // Opposite-vertex edge slots. Zero is a boundary, otherwise primitive + 1.
    std::unordered_map<int,std::array<int,3>> clothEdges;
    std::vector<std::string> primitiveObjects;
    std::vector<uint8_t> clothNormalMask; // shared signed axes with projection > 0.5
    std::vector<bool> clothMultipleObjects;
    unsigned clothWalkEdges=48; // fixed budget or maximum resolved automatic budget
    bool autoClothWalk=false;
    std::vector<unsigned> clothWalkByMaterial;
    unsigned clothWalkLimit(size_t material) const {
        return clothWalkByMaterial.empty() ? clothWalkEdges : clothWalkByMaterial.at(material);
    }
    bool clothRearCacheHit=false,clothWalkCacheHit=false;
    std::vector<uint8_t> clothRearMM; // optional per-primitive lower bound, 31 means beyond 30 mm
    std::vector<uint64_t> lightLinkMasks,shadowLinkMasks,lightLinkBits;
    // Dense bitsets indexed by primitive then 64-bit group word. A group of
    // UINT32_MAX means the light has no explicit rules and is unrestricted.
    size_t linkWordCount=0;
    std::vector<uint32_t> lightLinkGroup;
    std::vector<uint64_t> lightLinkWords,shadowLinkWords;
    bool hasLinks() const { return !lightLinkBits.empty(); }
    bool linkedLight(int light,int receiver) const {
        if(linkWordCount) {
            uint32_t group=lightLinkGroup.at(size_t(light));
            return group==UINT32_MAX || (lightLinkWords.at(size_t(receiver)*linkWordCount+group/64) & (uint64_t(1)<<(group%64)))!=0;
        }
        return !hasLinks() || lightLinkBits.at(size_t(light))==0 || (lightLinkBits.at(size_t(light)) & lightLinkMasks.at(size_t(receiver)))!=0;
    }
    bool linkedShadow(int light,int caster) const {
        if(linkWordCount) {
            uint32_t group=lightLinkGroup.at(size_t(light));
            return group==UINT32_MAX || (shadowLinkWords.at(size_t(caster)*linkWordCount+group/64) & (uint64_t(1)<<(group%64)))!=0;
        }
        return !hasLinks() || lightLinkBits.at(size_t(light))==0 || (lightLinkBits.at(size_t(light)) & shadowLinkMasks.at(size_t(caster)))!=0;
    }
    bool linkedOccluded(const Ray&,int light,Stats&,bool brute=false) const;
    std::vector<int> lights, order;
    std::vector<float> photometryData;
    std::vector<double> lightPowers;
    std::vector<double> lightCdf;
    std::vector<LightInfo> lightInfo;
    bool cacheLightGeometry=false;
    std::vector<LightGeometry> lightGeometry;
    std::vector<LightBranch> lightTree;
    std::vector<int> leafPosition;
    // Experimental stochastic cuts only. Indexed by leaf position.
    std::vector<int> cutLights;
    double cutRadiusRatio=0;
    Vec emissionRadiance(int primitive,Vec outgoing) const;
    void prepareLights();
    void buildLightTree();
    bool hasEnv() const;
    Vec envRadiance(Vec direction) const;
    // Row-major 8x4x8 spatial lattice, six signed dominant normal axes.
    ClearSegments segments;
    Vec gridOrigin{},gridScale{};
    std::vector<uint32_t> emitterCdf;
    int emitterScale=1;
    void buildEmitterGrid(int scaleFactor=1, bool fit=false);
    size_t emitterRow(Vec p,Vec n) const;
    double emitterProbability(size_t row,size_t index) const;
    int walkLightTree(Vec from,int target,double u,double& pdf,Stats* stats) const;
    std::vector<int> lightIndices;
    uint64_t buildRevision=0;
    BvhBuildOptions bvhBuild;
    BvhBuildStats bvhStats;
    bool maskChildren=false,binaryNear=false,interval8=false,intervalBounds=false,single8=false;
    unsigned leafBits=2;
    int leafBegin(int ref) const { return inlineLeaves ? ref>>leafBits : nodes[ref].begin; }
    int leafEnd(int ref,int first) const {
        return inlineLeaves ? first+1+(ref&((1<<leafBits)-1)) : nodes[ref].end;
    }
    int sahBins=16;
    bool sah=false,wide=false,simd=false;
    bool fold=false;
    bool eight=false,avx=false,nearFirst=false;
    bool reciprocal=false,cacheFaces=false,guardFaces=false;
    bool materialUV=false;
    std::vector<int> faceIndex;
    std::vector<FaceData> faceData;
    std::vector<LeafFace> leafFaces;
    std::vector<LeafKey> leafKeys;
    std::vector<LeanLeaf> leanLeaves;
    std::vector<LeafMask> leafMasks;
    void cacheLeafFaces(bool lean=false);
    int sphereMode=0, minLanes=2;
    double sphereGuardThreshold=1e-6;
    std::vector<int> packetByFirst;
    std::vector<Sphere4> sphereBlocks;
    void packSpheres();
    bool inlineLeaves=false,compact=false,adaptive=false,nearestOnly=false;
    bool prefetch8=false,history8=false;
    std::vector<Grid8> gridNodes;
    void packGrid8();
    std::vector<Small8> compactNodes;
    std::vector<BranchSlab> branchSlabs;
    void buildBranchSlabs(bool projectTriangles=false);
    bool tileBvh=false;
    std::vector<Tiled8> tiledNodes;
    void makeTiledNodes();
    void clusterCompact();
    void resolvePathHit(const Ray&,Hit&,Stats&,bool brute=false) const;
    void primaryQuad(const Ray*,Hit*,Stats&) const;
    static bool hasAvx2();
    std::vector<Node8> packed;
    static constexpr int stack8Capacity=160;
    int pack8(int root);
    void packByArea();
    static bool hasSimd();
    std::vector<Node> nodes;
    unsigned shadowScan=0;
    std::vector<uint32_t> shadowAux; // Optional positive-hit pretest for opaque shadow rays.
    std::vector<QuantizedNode> quantizedNodes;
    Box quantizationBounds;
    // GPU setup may defer per-material images until geometry has been uploaded.
    void load(const std::string& path, std::vector<std::string>* deferredMaps=nullptr);
    static TextureImage readAlbedo(const std::string& path);
    void build();
    void quantize();
    Box decode(const QuantizedNode& node) const;
    int buildNode(int begin,int end,int depth=0);
private:
    template<bool defer,bool linked=false> bool intersectGeometry(const Ray&,Hit&,Stats&,bool brute,bool any,int light=-1) const;
public:
    // Full preserves the public hit record. Path computes only attributes
    // consumed by trace(). A Path any-hit query promises only the boolean.
    bool intersect(const Ray& ray,Hit& h,Stats& stats,bool brute=false,bool any=false,
                   HitAttributes attributes=HitAttributes::Full) const;
    void lightProbabilities(Vec from, LightSampling mode, std::vector<double>& probabilities, Stats* stats=nullptr,Vec receiver={}) const;
    int sampleLight(Vec from, LightSampling mode, double u, double& probability,
                    std::vector<double>& scratch, Stats& stats,Vec receiver={}) const;
    // Optional Spatial scratch must still hold the same scene/from/receiver distribution.
    double lightPdf(int primitive,Vec from,Vec point,Vec normal,
                    LightSampling mode=LightSampling::Uniform, Stats* stats=nullptr,Vec receiver={},
                    const std::vector<double>* spatialAtFrom=nullptr) const;
};
struct Rng {
    uint64_t state, inc;
    explicit Rng(uint64_t seed);
    uint32_t next();
    double uniform() { return (double(next())+0.5)/4294967296.0; }
};
struct ShadowHistory {
    struct Entry { Ray ray; unsigned frame=0; bool visible=false; bool needsRecast=false; };
    Entry* path=nullptr; // levels entries, initially empty, one writer per path
    int levels=0;
    unsigned frame=1;
    Box changed;
    bool audit=false;
    uint64_t reused=0, wrong=0, scanChecks=0;
    // Optional reverse index: coarse 16^3 grid over scene bounds -> slot indices.
    std::vector<uint32_t> cellOffsets; // (nCells+1)
    std::vector<uint32_t> cellItems;   // slot indices
    Box indexBounds;
    int indexDim=16;
    bool lookup(const Ray& ray, const Entry& old) const;
    void buildIndex(const Entry* slots,size_t count,const Box& bounds);
    void invalidateByIndex(const Box& changedBox,Entry* slots,size_t count);
    void invalidateByScan(Entry* slots,size_t count);
};
struct DirectionProbe {
    int bin=-1;
    Vec direct;
};
// One pixel's current eight-sample block. Dimensions are filled on demand.
void pathSobolPacket8(uint32_t first,unsigned dim,uint32_t key,uint32_t* out);
struct PathSobolCache {
    uint32_t values[28][8];
    uint32_t valid=0,block=~uint32_t(0),key=0;
    bool profile=false;
    uint8_t used[28];
    uint64_t packets=0,usedLanes=0;
    uint32_t get(uint32_t sample,unsigned dim,uint32_t scramble) {
        uint32_t b=sample&~7u;
        if(b!=block || scramble!=key) { block=b; key=scramble; valid=0; }
        uint32_t bit=1u<<dim;
        if(!(valid&bit)) {
            pathSobolPacket8(b,dim,scramble,values[dim]);
            valid|=bit;
            if(profile) { ++packets; used[dim]=0; }
        }
        if(profile && !(used[dim]&(1u<<(sample&7u)))) {
            used[dim]|=uint8_t(1u<<(sample&7u));
            ++usedLanes;
        }
        return values[dim][sample&7u];
    }
};
#ifdef RT_WITH_EMBREE
// Direct-light visibility affects only the added radiance, not subsequent
// scattering. The owner must flush the remaining rays before closing a pixel or row.
struct PendingShadows {
    unsigned width=0,count=0,scalarBelow=0;
    bool coherent=false;
    Ray rays[8];
    Vec weights[8],sum{};
    Vec* sink=nullptr;
    Vec* owners[8];
    void flush(const Scene&,Stats&);
    void add(const Scene&,Stats&,const Ray&,Vec);
};
#endif
// First visible surface for the exact camera path, used for denoiser guides.
struct PrimaryDenoiseGuide { Vec albedo{},normal{}; };
struct VisibilityTile;
struct Options {
    VisibilityTile* visibilityTile=nullptr;
    // Optional hit for the exact camera ray at trace depth 1. Providers must
    // preserve the ray used by trace; later bounces always intersect normally.
    const Hit* firstHit=nullptr;
#ifdef RT_WITH_EMBREE
    PendingShadows* pending=nullptr;
#endif
    HitAttributes hitAttributes=HitAttributes::Full;
    int prefixDepth=0, prefixCount=0;
    bool terminalNee=false; int sobolSlots=28;
    bool strataShadow=false, digitShift=false, pathSobol=false; uint32_t sampleId=0, scramble=0;
    bool pathSobolPacket=false;
    PathSobolCache* sobolCache=nullptr;
    // Optional maxDepth+1 outputs for surface-only, non-terminal-NEE traces.
    // Entry d equals a trace stopped at depth d with the same random stream.
    Vec* transportLayers=nullptr; // depth, lobe or source-major lobe sums, owned by the worker
    Vec* depthSnapshots=nullptr;
    // Optional additive per-pixel bins. Entry d sums emission contributions
    // whose complete light path has d vertices (including the light).
    Vec* depthEnergy=nullptr;
    ShadowHistory* history=nullptr;
    int maxDepth=8, rrDepth=0;
    bool brute=false,eagerShadows=false,nee=true,quantized=false;
    bool stochasticAlbedo=false,stochasticNormal=false;
    const EnvironmentDistribution* environmentDistribution=nullptr;
    LightSampling lightSampling=LightSampling::Uniform;
    unsigned projectedQuad=0; // 1: above horizon, 2: also clip crossing quads
    double directBound=0;
    double directBudget=0;
    double shadowRoulette=0;
    double rrGuide=0;
    bool rrAntithetic=false;
    DirectionProbe* probe=nullptr;
    // Optional additive per-emitter radiance, indexed in Scene::lights order.
    std::vector<Vec>* contributions=nullptr;
    // Optional additive environment radiance, including environment NEE and
    // escape contributions. The caller owns and clears the accumulator.
    Vec* environmentContribution=nullptr;
    // Optional additive non-light remainder, currently unlit surface radiance.
    Vec* remainderContribution=nullptr;
    PrimaryDenoiseGuide* primaryDenoiseGuide=nullptr;
};
enum class QualityPolicy { Custom, Reference, Fast };
QualityPolicy parseQualityPolicy(const std::string&);
void applyQualityPolicy(Options&, QualityPolicy);
struct CameraFrame { Vec eye,forward,right,up; double scale=0; int width=0,height=0;
    double aperture=0, focalDistance=0; int apertureBlades=0; double pupilShift=0, spherical=0; };
CameraFrame makeCameraFrame(const Scene& s);
Ray cameraRay(const CameraFrame& frame,double x,double y,double lensU=-1,double lensV=-1);
Ray cameraRay(const Scene& s,double x,double y,double lensU=-1,double lensV=-1);
double chooseGridForView(Scene& s);
// d points toward the surface. Below-surface VNDF reflections are null events.
Vec visibleReflection(Vec n,Vec d,double a,Rng& rng);
double proposalPdf(double a,double mix,Vec n,Vec d,Vec wi);
Vec trace(const Scene& s,Ray ray,Rng& rng,const Options& opt,Stats& stats,Rng* shadowRng=nullptr,Vec* emission=nullptr,Vec* secondXYZ=nullptr);
Vec traceWithPrimaryHit(const Scene& s,Ray ray,Rng& rng,const Options& opt,Stats& stats,
                        Rng* shadowRng=nullptr,Vec* emission=nullptr,Vec* secondXYZ=nullptr);
double shadowSurvivalProbability(double bound,double tau);
double guideSurvivalProbability(double importance,double target);
double powerHeuristic(double a,double b);
double hgPhase(double cosine,double g);
void writePfm(const std::string& path,int width,int height,const std::vector<Vec>& pixels);
}
