#include "../include/transport_aov.h"
#ifdef RT_REPLAY
#include "replay.hpp"
#endif
#include <sstream>
#include "rt.hpp"
#include "visibility_tile.hpp"
#include "bvh_occupancy.hpp"
#include "bvh_auto.hpp"
#include "cpu_primary.hpp"
#include "image_region.hpp"
#include "frame_workers.hpp"
#include "tile_schedule.hpp"
#include "camera2d.h"
#include "emitter_cv.hpp"
#include "sample_budget.hpp"
#include "motion_cli.hpp"
#include "spectral_cli.hpp"
#include <chrono>
#include <cstring>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <memory>
#include <optional>
#include <stdexcept>
#include "worker_placement.hpp"

// Headerless top-to-bottom RGB float32, explicitly little endian.
static void writeEmissionRaw(const std::string& path,const std::vector<rt::Vec>& pixels) {
    std::ofstream out(path,std::ios::binary);
    if(!out) throw std::runtime_error("cannot open emission AOV");
    for(const auto& p:pixels) for(double x:{p.x,p.y,p.z}) {
        float f=static_cast<float>(x);
        uint32_t bits;
        std::memcpy(&bits,&f,sizeof(bits));
        unsigned char bytes[4]={static_cast<unsigned char>(bits),static_cast<unsigned char>(bits>>8),
            static_cast<unsigned char>(bits>>16),static_cast<unsigned char>(bits>>24)};
        out.write(reinterpret_cast<const char*>(bytes),4);
    }
    if(!out) throw std::runtime_error("cannot write emission AOV");
}

int main(int argc,char** argv) {
    using namespace rt;
    if(argc<6) {
        std::cerr<<"usage: rt_render scene.rt output.pfm spp seed max_depth [--bvh-local|--bvh-hot] [--bvh-branch-mask|--bvh-branch-auto|--bvh-branch-faces] [--projected-quad | --projected-quad-horizon] [--visibility-bits 2..12 [--visibility-audit]] [--z-sampler] [--primary-quad|--quad-auto] [--bvh-compare] [--task-chunk 0..256] [--task-dynamic] [--task-assist] [--task-history] [--task-compare] [--task-pe|--task-pe-auto] [--task-split] [--region X Y WIDTH HEIGHT] [--region-output full|crop] [--spectral-table file [--spectral-depths 2,4,6,8 | --spectral-tails 6,10,15] | --spectral-pair A B] [--path-sobol | --path-mode full|first|light|select|off] [--terminal-nee] [--prefix-depth 1|2|3] [--digit-shift] [--strata-shadow] [--antithetic-camera | --camera-iid | --camera-strata | --camera-pair | --camera-mj | --camera-cmj | --camera-sobol | --camera-center | --camera-center-raster | --camera-shared-jitter | --camera-shared-jitter-raster | --camera-shared-jitter-raster-auto] [--density-grid raw33f --grid-flat | --grid-auto | --grid-view] [--brute] [--quantized-bvh] [--sah | --sah-bins 4|8|16|32] [--leaf-size 1..8] [--binary-near] [--sah-sweep N] [--sah-stop C] [--cache-build] [--sah-longest] [--sah-sparse] [--sah-pack C] [--stream-pack] [--mask-children] [--single8] [--interval8] [--motion frames.txt rebuild|full|refit|auto|sweep|reuse|samples|bounded] [--motion-reseed] [--defer-hit | --material-uv] [--fold] [--wide | --simd | --bvh8 | --avx2] [--near-first | --near-auto | --near-min] [--inline-leaves | --compact8] [--sphere4 filter|full|guard|filter-guard 2|3|4] [--sphere-guard-eps X] [--profile-pack] [--cache-faces] [--guard-faces] [--cache-light-geometry] [--cache-camera-frame] [--emitter-cv | --guard-cv | --guard-bvh | --guard-fraction] [--sample-budget raw8] [--grid-scale 1|2|4] [--grid-fit] [--clear-segments | --audit-clear] [--reciprocal] [--workers N] [--tile 16|32] [--edge-pilot 4|8 | --pilot-pattern strata|lattice|long] [--resident-bvh N | --resident N] [--eager-shadows] [--no-nee] [--rr-depth N] [--rr-guide T] [--rr-antithetic] [--direct-bound EPS | --direct-budget E | --shadow-roulette TAU] [--light-sampling uniform|power|spatial|tree|grid] [--light-cut R] [--shadow-packet 4|8 --shadow-packet-fallback 4|8 --shadow-coherent]\n";
        std::cerr<<"Optional path sampler: --path-sobol-packet [--sobol-packet-profile]; environment: --env-nee [--env-uniform-share VALUE]; texture: --stochastic-albedo | --stochastic-normal; denoise guides: --denoise-aov prefix\n";
        return 2;
    }
    try {
        bool branchFaces=false,branchAuto=false,branchMask=false,occupancy8=false,grid8=false,history8=false,prefetch8=false,bvhCompare=false,localBVH=false,leanBVH=false,hotBVH=false,primaryQuad=false,autoQuad=false;
        bool taskPE=false,taskAuto=false,taskSplit=false;
        bool taskDynamic=false,taskAssist=false,taskHistory=false,taskCompare=false;
        int workers=1,edgePilot=0,tile=0,taskChunk=1;
        bool regionEnabled=false;
        int regionX=0,regionY=0,regionWidth=0,regionHeight=0;
        std::string regionOutputMode="full";
        bool regionOutputSpecified=false;
        bool sobolProfile=false;
        bool environmentNee=false,environmentShareSpecified=false;
        double environmentUniformShare=.1;
        int sahBins=16; bool skipCustom=false;
        BvhBuildOptions bvhBuild;
        bool maskChildren=false,binaryNear=false,interval8=false,single8=false,explicitLeaf=false,guardFaces=false;
        int gridFactor=1; bool gridFit=false;
        std::string budgetPath,emissionPath,denoiseAovPath,motionPath,motionPolicy;
        bool motionReseed=false;
        SpectralInput spectrum;
        int spp=std::stoi(argv[3]); uint64_t seed=std::stoull(argv[4]);
        double lightCut=0;
        int visibilityBits=0; bool auditTile=false,zSampler=false;
        bool materialUV=false;
        Options opt; opt.maxDepth=std::stoi(argv[5]);
        QualityPolicy qualityPolicy=QualityPolicy::Custom;
        if(spp<1 || opt.maxDepth<1 || opt.maxDepth>1024) throw std::runtime_error("invalid spp or depth");
        std::string grid; bool flat=false,autoGrid=false,viewGrid=false;
        double viewEmpty=-1;
        int sphereMode=0,minLanes=2,rounds=0,repeats=0,tileRounds=0; double sphereGuardThreshold=1e-6; bool clearSegments=false,auditClear=false,guardBvh=false,guardFraction=false,guardCV=false,emitterCV=false,reciprocal=false,profilePack=false,cacheFaces=false,cacheLightGeometry=false,cacheCameraFrame=false;
        bool inlineLeaves=false,compact=false,adaptive=false,nearestOnly=false,tileBvh=false;
        bool fold=false,eight=false,avx=false,nearFirst=false,sah=false,wide=false,simd=false; bool paired=false; int camera=0;
        bool centerCamera=false,centerRaster=false,centerRasterRoi=false,centerRasterAuto=false;
        bool centerTemporalSequence=false;
        bool centerTemporalSequenceBatch=false;
        bool centerTemporalRasterBatch=false;
        uint32_t cameraSequenceIndex=0;
        uint32_t cameraSequenceCount=0;
        uint32_t cameraSequencePass=0;
        uint64_t cameraSequenceKey=0;
        double sharedCameraX=.5,sharedCameraY=.5;
#ifdef RT_WITH_EMBREE
        std::string backend="native",emitterMode="all";
        bool robust=false,sphereBvh=false;
        double spherePad=0;
        int primaryPacket=0,shadowPacket=0,shadowPacketFallback=0;
        bool shadowRow=false,shadowCoherent=false;
#endif
        for(int i=6;i<argc;++i) {
            std::string a=argv[i];
            if(spectrum.consume(a,i,argc,argv)) continue;
            if(a=="--region" && i+4<argc && !regionEnabled) {
                regionEnabled=true;
                regionX=std::stoi(argv[++i]); regionY=std::stoi(argv[++i]);
                regionWidth=std::stoi(argv[++i]); regionHeight=std::stoi(argv[++i]);
                continue;
            }
            if(a=="--region-output" && i+1<argc && !regionOutputSpecified) {
                regionOutputSpecified=true;
                regionOutputMode=argv[++i];
                if(regionOutputMode!="full" && regionOutputMode!="crop")
                    throw std::runtime_error("--region-output must be full or crop");
                continue;
            }
            if(a=="--env-nee") environmentNee=true;
            else if(a=="--env-uniform-share" && i+1<argc && !environmentShareSpecified) {
                environmentShareSpecified=true;
                std::string value=argv[++i]; size_t consumed=0;
                environmentUniformShare=std::stod(value,&consumed);
                if(consumed!=value.size() || !std::isfinite(environmentUniformShare) ||
                   environmentUniformShare<1e-6 || environmentUniformShare>1)
                    throw std::runtime_error("--env-uniform-share requires a finite value in [1e-6,1]");
            }
            else if(a=="--stochastic-albedo") opt.stochasticAlbedo=true;
            else if(a=="--stochastic-normal") opt.stochasticNormal=true;
            else if(a=="--antithetic-camera") paired=true;
            else if(a=="--camera-center" || a=="--camera-center-raster") {
                if(centerCamera || camera!=0) throw std::runtime_error("choose one camera sampler");
                centerCamera=true; centerRaster=a!="--camera-center";
                camera=7;
            }
            else if(a=="--camera-shared-jitter" || a=="--camera-shared-jitter-raster" ||
                    a=="--camera-shared-jitter-raster-auto") {
                if(centerCamera || camera!=0) throw std::runtime_error("choose one camera sampler");
                centerCamera=true;
                centerRaster=a!="--camera-shared-jitter";
                centerRasterAuto=a=="--camera-shared-jitter-raster-auto";
                camera=centerRasterAuto?9:8;
            }
            else if(a=="--camera-shared-sobol" || a=="--camera-shared-sobol-raster") {
                if(i+2>=argc) throw std::runtime_error("shared Sobol sampler requires sequence index and key");
                if(centerCamera || camera!=0) throw std::runtime_error("choose one camera sampler");
                const unsigned long long index=std::stoull(argv[++i]);
                if(index>=8388608ULL) throw std::runtime_error("shared Sobol sequence index must be below 2^23");
                cameraSequenceIndex=uint32_t(index);
                cameraSequenceKey=std::stoull(argv[++i]);
                centerCamera=true; centerRaster=a=="--camera-shared-sobol-raster";
                centerTemporalSequence=true;
                camera=centerRaster?11:10;
            }
            else if(a=="--camera-shared-sobol-range" || a=="--camera-shared-sobol-raster-range") {
                if(i+3>=argc) throw std::runtime_error("shared Sobol range requires start index, sample count, and key");
                if(centerCamera || camera!=0) throw std::runtime_error("choose one camera sampler");
                const unsigned long long start=std::stoull(argv[++i]);
                const unsigned long long count=std::stoull(argv[++i]);
                cameraSequenceKey=std::stoull(argv[++i]);
                if(start>=8388608ULL || count==0 || count>8388608ULL-start)
                    throw std::runtime_error("shared Sobol range must be nonempty and remain below 2^23");
                if(count!=unsigned(spp))
                    throw std::runtime_error("shared Sobol range count must match the spp argument");
                if(count-1>std::numeric_limits<uint64_t>::max()-seed)
                    throw std::runtime_error("shared Sobol range path seed overflows uint64");
                cameraSequenceIndex=uint32_t(start);
                cameraSequenceCount=uint32_t(count);
                centerCamera=true; centerTemporalSequence=true; centerTemporalSequenceBatch=true;
                centerTemporalRasterBatch=a=="--camera-shared-sobol-raster-range";
                centerRaster=centerTemporalRasterBatch;
                camera=centerTemporalRasterBatch?13:12;
            }
#ifdef RT_WITH_EMBREE
            else if(a=="--embree-mode" && i+1<argc) backend=argv[++i];
            else if(a=="--embree-emitters" && i+1<argc) emitterMode=argv[++i];
            else if(a=="--embree-only") skipCustom=true;
            else if(a=="--embree-sphere-bvh") sphereBvh=true;
            else if(a=="--embree-pad" && i+1<argc) spherePad=std::stod(argv[++i]);
            else if(a=="--embree-robust") robust=true;
            else if(a=="--primary-packet" && i+1<argc) primaryPacket=std::stoi(argv[++i]);
            else if(a=="--shadow-row") shadowRow=true;
            else if(a=="--shadow-coherent") shadowCoherent=true;
            else if(a=="--shadow-packet" && i+1<argc) shadowPacket=std::stoi(argv[++i]);
            else if(a=="--shadow-packet-fallback" && i+1<argc) shadowPacketFallback=std::stoi(argv[++i]);
#endif
            else if(a=="--path-sobol") { opt.pathSobol=true; opt.sobolSlots=28; }
            else if(a=="--path-sobol-packet") { opt.pathSobol=true; opt.sobolSlots=28; opt.pathSobolPacket=true; }
            else if(a=="--sobol-packet-profile") sobolProfile=true;
            else if(a=="--strata-shadow") opt.strataShadow=true;
            else if(a=="--digit-shift") opt.digitShift=true;
            else if(a=="--prefix-depth" && i+1<argc) opt.prefixDepth=std::stoi(argv[++i]);
            else if(a=="--terminal-nee") opt.terminalNee=true;
            else if(a=="--path-mode" && i+1<argc) {
                std::string mode=argv[++i];
                opt.sobolSlots=mode=="full"?28:mode=="first"?7:mode=="light"?3:
                               mode=="select"?1:mode=="off"?0:-1;
                if(opt.sobolSlots<0) throw std::runtime_error("invalid path mode");
                opt.pathSobol=opt.sobolSlots!=0;
            }
            else if(a=="--camera-iid") camera=1;
            else if(a=="--camera-strata") camera=2;
            else if(a=="--camera-pair") camera=3;
            else if(a=="--camera-mj") camera=4;
            else if(a=="--camera-cmj") camera=5;
            else if(a=="--camera-sobol") camera=6;
            else if(a=="--visibility-bits" && i+1<argc) {
                visibilityBits=std::stoi(argv[++i]);
                if(visibilityBits<2 || visibilityBits>12) throw std::runtime_error("visibility bits outside 2..12");
            }
            else if(a=="--visibility-audit") auditTile=true;
            else if(a=="--z-sampler") { camera=6; opt.pathSobol=true; opt.sobolSlots=28; zSampler=true; }
            else if(a=="--density-grid" && i+1<argc) grid=argv[++i];
            else if(a=="--grid-flat") flat=true;
            else if(a=="--grid-view") viewGrid=true;
            else if(a=="--grid-auto") autoGrid=true;
            else if(a=="--brute") opt.brute=true;
            else if(a=="--fold") fold=true;
            else if(a=="--leaf-size" && i+1<argc) {
                explicitLeaf=true;
                bvhBuild.leafSize=std::stoi(argv[++i]);
                if(bvhBuild.leafSize<1 || bvhBuild.leafSize>8)
                    throw std::runtime_error("--leaf-size must be between 1 and 8");
            }
            else if(a=="--sah-sweep" && i+1<argc) {
                sah=true; bvhBuild.sweepLimit=std::stoi(argv[++i]);
                if(bvhBuild.sweepLimit<2) throw std::runtime_error("--sah-sweep needs a limit of at least 2");
            }
            else if(a=="--sah-stop" && i+1<argc) {
                sah=true; bvhBuild.traversalCost=std::stod(argv[++i]);
                if(!(bvhBuild.traversalCost>0 && std::isfinite(bvhBuild.traversalCost)))
                    throw std::runtime_error("--sah-stop needs a finite positive cost");
            }
            else if(a=="--cache-build") bvhBuild.cacheGeometry=true;
            else if(a=="--sah-sparse") { sah=true; bvhBuild.sparseBins=true; }
            else if(a=="--stream-pack") bvhBuild.streamPack=true;
            else if(a=="--sah-longest") { sah=true; bvhBuild.longestAxis=true; }
            else if(a=="--sah-pack" && i+1<argc) {
                bvhBuild.packCost=std::stod(argv[++i]);
                if(!(bvhBuild.packCost>=0 && std::isfinite(bvhBuild.packCost)))
                    throw std::runtime_error("--sah-pack needs a finite nonnegative second block cost");
            }
            else if(a=="--mask-children") maskChildren=true;
            else if(a=="--interval8") interval8=true;
            else if(a=="--motion-reseed") motionReseed=true;
            else if(a=="--motion" && i+2<argc && motionPath.empty()) {
                motionPath=argv[++i]; motionPolicy=argv[++i];
                if(motionPath.empty()) throw std::runtime_error("empty motion path");
                motion::parsePolicy(motionPolicy);
            }
            else if(a=="--single8") single8=true;
            else if(a=="--binary-near") binaryNear=true;
            else if(a=="--defer-hit" || a=="--material-uv") {
                materialUV|=a=="--material-uv";
                opt.hitAttributes=HitAttributes::Path;
            }
            else if(a=="--sah") sah=true;
            else if(a=="--sah-bins" && i+1<argc) {
                sah=true; sahBins=std::stoi(argv[++i]);
                if(sahBins!=4 && sahBins!=8 && sahBins!=16 && sahBins!=32)
                    throw std::runtime_error("expected 4,8,16,32 SAH bins");
            }
            else if(a=="--bvh8") eight=true;
            else if(a=="--avx2") eight=avx=true;
#ifndef RT_REPLAY
            else if(a=="--pilot-pattern" && i+1<argc) {
                std::string pattern=argv[++i];
                if(edgePilot) throw std::runtime_error("Duplicate pilot mode");
                if(pattern=="strata") edgePilot=21;
                else if(pattern=="lattice") edgePilot=23;
                else if(pattern=="long") edgePilot=26;
                else throw std::runtime_error("Expected strata, lattice or long");
            }
            else if(a=="--edge-pilot" && i+1<argc) {
                if(edgePilot) throw std::runtime_error("Duplicate pilot mode");
                edgePilot=std::stoi(argv[++i]);
                if(edgePilot!=4 && edgePilot!=8) throw std::runtime_error("Expected 4 or 8 neighbors");
            }
            else if(a=="--workers" && i+1<argc) {
                workers=std::stoi(argv[++i]);
                if(workers<1 || workers>128) throw std::runtime_error("expected 1..128 workers");
#ifdef RT_REPLAY
                if(workers!=1) throw std::runtime_error("capture replay requires one worker");
#endif
            }
            else if(a=="--bvh-compare") bvhCompare=true;
            else if(a=="--bvh-grid8") grid8=localBVH=true;
            else if(a=="--bvh-history") history8=prefetch8=true;
            else if(a=="--bvh-prefetch") prefetch8=true;
            else if(a=="--bvh-branch-auto") branchAuto=interval8=true;
            else if(a=="--bvh-branch-faces") branchFaces=branchMask=interval8=true;
            else if(a=="--bvh-branch-mask") branchMask=interval8=true;
            else if(a=="--bvh-occupancy") occupancy8=true;
            else if(a=="--bvh-lean") leanBVH=hotBVH=localBVH=true;
            else if(a=="--bvh-hot") hotBVH=localBVH=true;
            else if(a=="--quad-auto") autoQuad=primaryQuad=true;
            else if(a=="--bvh-local") localBVH=true;
            else if(a=="--primary-quad") primaryQuad=true;
            else if(a=="--task-pe-auto") taskAuto=true;
            else if(a=="--task-pe") taskPE=true;
            else if(a=="--task-split") taskSplit=true;
            else if(a=="--task-compare") taskCompare=true;
            else if(a=="--task-dynamic") taskDynamic=true;
            else if(a=="--task-assist") taskAssist=true;
            else if(a=="--task-history") taskHistory=true;
            else if(a=="--task-chunk" && i+1<argc) {
                std::string value=argv[++i];
                size_t used=0;
                taskChunk=std::stoi(value,&used);
                if(used!=value.size() || taskChunk<0 || taskChunk>256)
                    throw std::runtime_error("expected task chunk 0 (static) or 1..256");
            }
            else if(a=="--tile" && i+1<argc) {
                tile=std::stoi(argv[++i]);
                if(tile!=16 && tile!=32) throw std::runtime_error("expected 16 or 32 tile size");
            }
            else if(a=="--resident" && i+1<argc) {
                repeats=std::stoi(argv[++i]);
                if(repeats<1 || repeats>10000) throw std::runtime_error("expected 1..10000 repeats");
            }
            else if(a=="--resident-tile" && i+1<argc) {
                tileRounds=std::stoi(argv[++i]);
                if(tileRounds<1 || tileRounds>1000) throw std::runtime_error("expected 1..1000 tile rounds");
            }
            else if(a=="--resident-bvh" && i+1<argc) {
                rounds=std::stoi(argv[++i]);
                if(rounds<1 || rounds>1000) throw std::runtime_error("expected 1..1000 rounds");
                avx=eight=compact=adaptive=sah=cacheFaces=reciprocal=true;
                sphereMode=2; minLanes=3;
            }
#endif
            else if(a=="--reciprocal") reciprocal=true;
            else if(a=="--near-auto") adaptive=true;
            else if(a=="--near-min") nearestOnly=true;
            else if(a=="--clear-segments") clearSegments=true;
            else if(a=="--audit-clear") clearSegments=auditClear=true;
            else if(a=="--grid-scale" && i+1<argc) gridFactor=std::stoi(argv[++i]);
            else if(a=="--grid-fit") gridFit=true;
            else if(a=="--sample-budget" && i+1<argc) budgetPath=argv[++i];
            else if(a=="--emission-aov" && i+1<argc) emissionPath=argv[++i];
            else if(a=="--denoise-aov" && i+1<argc && denoiseAovPath.empty()) denoiseAovPath=argv[++i];
            else if(a=="--guard-bvh") guardBvh=guardCV=emitterCV=true;
            else if(a=="--guard-fraction") guardFraction=guardBvh=guardCV=emitterCV=true;
            else if(a=="--guard-cv") guardCV=emitterCV=true;
            else if(a=="--emitter-cv") emitterCV=true;
            else if(a=="--cache-faces") cacheFaces=true;
            else if(a=="--guard-faces") guardFaces=true;
            else if(a=="--cache-light-geometry") cacheLightGeometry=true;
            else if(a=="--cache-camera-frame") cacheCameraFrame=true;
            else if(a=="--profile-pack") profilePack=true;
            else if(a=="--sphere4" && i+2<argc) {
                std::string variant=argv[++i]; minLanes=std::stoi(argv[++i]);
                sphereMode=variant=="filter-guard" ? 4 : variant=="guard" ? 3 :
                           variant=="full" ? 2 : variant=="filter" ? 1 : 0;
                if(!sphereMode || minLanes<2 || minLanes>4) throw std::runtime_error("Invalid sphere4 configuration");
            }
            else if(a=="--sphere-guard-eps" && i+1<argc) {
                sphereGuardThreshold=std::stod(argv[++i]);
                if(!std::isfinite(sphereGuardThreshold) || sphereGuardThreshold<=0 || sphereGuardThreshold>1)
                    throw std::runtime_error("sphere guard threshold must be in (0,1]");
            }
            else if(a=="--inline-leaves") inlineLeaves=true;
            else if(a=="--compact8") compact=true;
            else if(a=="--tile-bvh4") tileBvh=true;
            else if(a=="--near-first") nearFirst=true;
            else if(a=="--wide") wide=true;
            else if(a=="--simd") wide=simd=true;
            else if(a=="--quantized-bvh") opt.quantized=true;
            else if(a=="--eager-shadows") opt.eagerShadows=true;
            else if(a=="--projected-quad") opt.projectedQuad=1;
            else if(a=="--projected-quad-horizon") opt.projectedQuad=2;
            else if(a=="--no-nee") opt.nee=false;
            else if(a=="--quality" && i+1<argc) qualityPolicy=parseQualityPolicy(argv[++i]);
            else if(a=="--light-cut" && i+1<argc) {
                lightCut=std::stod(argv[++i]);
                if(!(lightCut>0 && lightCut<=1)) throw std::runtime_error("expected light cut ratio in (0,1]");
            }
            else if(a=="--light-sampling" && i+1<argc) {
                std::string mode=argv[++i];
                if(mode=="uniform") opt.lightSampling=LightSampling::Uniform;
                else if(mode=="grid") opt.lightSampling=LightSampling::Grid;
                else if(mode=="tree") opt.lightSampling=LightSampling::Tree;
                else if(mode=="power") opt.lightSampling=LightSampling::Power;
                else if(mode=="spatial") opt.lightSampling=LightSampling::Spatial;
                else throw std::runtime_error("invalid light sampling mode");
            }
            else if(a=="--rr-depth" && i+1<argc) {
                opt.rrDepth=std::stoi(argv[++i]);
                if(opt.rrDepth<1) throw std::runtime_error("invalid roulette depth");
            } else if(a=="--rr-guide" && i+1<argc) {
                opt.rrGuide=std::stod(argv[++i]);
                if(!std::isfinite(opt.rrGuide) || opt.rrGuide<=0) throw std::runtime_error("invalid guide target");
            } else if(a=="--rr-antithetic") opt.rrAntithetic=true;
            else if(a=="--direct-bound" && i+1<argc) {
                opt.directBound=std::stod(argv[++i]);
                if(!std::isfinite(opt.directBound) || opt.directBound<0) throw std::runtime_error("invalid bound");
            } else if(a=="--direct-budget" && i+1<argc) {
                opt.directBudget=std::stod(argv[++i]);
                if(!std::isfinite(opt.directBudget) || opt.directBudget<0) throw std::runtime_error("invalid budget");
            } else if(a=="--shadow-roulette" && i+1<argc) {
                opt.shadowRoulette=std::stod(argv[++i]);
                if(!std::isfinite(opt.shadowRoulette) || opt.shadowRoulette<0) throw std::runtime_error("invalid roulette threshold");
            } else throw std::runtime_error("unknown option: "+a);
        }
        // Convenience preset, also reproducible as separate build/visit
        // options without the specialized one-leaf traversal.
        if(single8) {
            if((explicitLeaf && bvhBuild.leafSize!=1) || sphereMode || tileBvh ||
               tileRounds || rounds || opt.brute || opt.quantized || wide || binaryNear)
                throw std::runtime_error("--single8 requires singleton compact leaves with ordinary rendering");
            bvhBuild.leafSize=1;
            if(bvhBuild.packCost<0) bvhBuild.packCost=0;
            bvhBuild.cacheGeometry=true;
            avx=eight=compact=sah=adaptive=reciprocal=maskChildren=cacheFaces=true;
            opt.hitAttributes=HitAttributes::Path;
        }
        applyQualityPolicy(opt,qualityPolicy);
        if(int(opt.directBound>0)+int(opt.directBudget>0)+int(opt.shadowRoulette>0)>1)
            throw std::runtime_error("choose bound, budget, or shadow roulette");
        if(opt.rrGuide>0 && opt.rrDepth==0) throw std::runtime_error("rr guide requires rr depth");
        if(opt.rrAntithetic && opt.rrDepth==0) throw std::runtime_error("RR antithetic pairing requires rr depth");
        if(camera==8 || camera==9) {
            // One independently seeded subpixel point is shared by every pixel
            // in this frame. Keep it separate from each pixel's path RNG.
            Rng jitterRng(seed^0x8cb92baa3f3d8dd7ULL);
            sharedCameraX=jitterRng.uniform();
            sharedCameraY=jitterRng.uniform();
            // The auto gate is a raster-selection policy, not a camera
            // sampler. Both accepted and rejected frames use mode 8's exact
            // shared-jitter path through the pixel loop.
            if(camera==9) camera=8;
        } else if(centerTemporalSequence) {
            const uint32_t key=camera2d::cameraHash(
                uint32_t(cameraSequenceKey)^camera2d::cameraHash(uint32_t(cameraSequenceKey>>32)));
            sharedCameraX=(camera2d::cameraSobol(cameraSequenceIndex,0,key)+.5)/8388608.;
            sharedCameraY=(camera2d::cameraSobol(cameraSequenceIndex,1,key)+.5)/8388608.;
        }
        using clock=std::chrono::steady_clock;
        auto ms=[](auto a,auto b) { return std::chrono::duration<double,std::milli>(b-a).count(); };
        const auto loadStart=std::chrono::steady_clock::now();
        Scene scene; scene.load(argv[1]);
        scene.materialUV=materialUV;
        const double sceneLoadMs=std::chrono::duration<double,std::milli>(
            std::chrono::steady_clock::now()-loadStart).count();
        if(regionOutputMode=="crop" && !regionEnabled)
            throw std::runtime_error("--region-output crop requires --region");
        if(regionEnabled) {
            const int64_t right=int64_t(regionX)+regionWidth,bottom=int64_t(regionY)+regionHeight;
            if(regionX<0 || regionY<0 || regionWidth<=0 || regionHeight<=0 ||
               right>scene.width || bottom>scene.height)
                throw std::runtime_error("--region must be a positive rectangle inside the scene resolution");
            if(edgePilot || !motionPath.empty())
                throw std::runtime_error("--region is unavailable with edge pilot or motion rendering");
            if(regionOutputMode=="crop" && (!emissionPath.empty() || !spectrum.second.empty() || spectrum.count))
                throw std::runtime_error("--region-output crop supports beauty and denoise AOV output; emission and spectral sidecars require full output");
        }
        if(!denoiseAovPath.empty()) {
            if(scene.medium.enabled || !spectrum.first.empty() || edgePilot || rounds || repeats || tileRounds || !motionPath.empty())
                throw std::runtime_error("denoise AOV requires single-frame RGB surface rendering");
            const auto beautyPath=std::filesystem::absolute(argv[2]).lexically_normal();
            const auto albedoPath=std::filesystem::absolute(denoiseAovPath+".albedo.pfm").lexically_normal();
            const auto normalPath=std::filesystem::absolute(denoiseAovPath+".normal.pfm").lexically_normal();
            if(beautyPath==albedoPath || beautyPath==normalPath ||
               (!emissionPath.empty() && (std::filesystem::absolute(emissionPath).lexically_normal()==albedoPath ||
                                          std::filesystem::absolute(emissionPath).lexically_normal()==normalPath)))
                throw std::runtime_error("denoise AOV output conflicts with beauty output");
            if(std::filesystem::exists(denoiseAovPath+".albedo.pfm") || std::filesystem::exists(denoiseAovPath+".normal.pfm"))
                throw std::runtime_error("denoise AOV output exists");
#ifdef RT_WITH_EMBREE
            if(primaryPacket || shadowPacket || shadowRow) throw std::runtime_error("denoise AOV requires scalar tracing");
#endif
#ifdef RT_REPLAY
            throw std::runtime_error("denoise AOV is unavailable for replay");
#endif
        }
        if(scene.hasLinks() && (!opt.nee || emitterCV || guardCV || clearSegments || auditClear ||
           edgePilot || rounds || repeats || tileRounds || !budgetPath.empty() || !motionPath.empty() ||
           !spectrum.first.empty()))
            throw std::runtime_error("light/shadow linking requires NEE and ordinary surface rendering");
#ifdef RT_WITH_EMBREE
        if(scene.hasLinks() && (primaryPacket || shadowPacket || shadowRow))
            throw std::runtime_error("light/shadow linking requires scalar tracing");
#endif
#ifdef RT_REPLAY
        if(scene.hasLinks()) throw std::runtime_error("light/shadow linking is unavailable for replay");
#endif
        if((opt.stochasticAlbedo || opt.stochasticNormal) && (environmentNee || opt.pathSobol || opt.prefixDepth || edgePilot ||
           !budgetPath.empty() || !motionPath.empty() || !spectrum.first.empty() || scene.medium.enabled ||
           emitterCV || guardCV || clearSegments || auditClear || rounds || repeats || tileRounds))
            throw std::runtime_error("--stochastic-albedo / --stochastic-normal require ordinary RGB surface tracing without advanced sampling modes");
#ifdef RT_WITH_EMBREE
        if((opt.stochasticAlbedo || opt.stochasticNormal) && (primaryPacket || shadowPacket || shadowRow))
            throw std::runtime_error("stochastic texture modes require scalar tracing");
#endif
#ifdef RT_REPLAY
        if(opt.stochasticAlbedo || opt.stochasticNormal) throw std::runtime_error("stochastic texture modes are unavailable for replay");
#endif
        std::unique_ptr<EnvironmentDistribution> environmentDistribution;
        double environmentDistributionMs=0;
        uint64_t environmentDistributionBytes=0;
        if(environmentShareSpecified && !environmentNee)
            throw std::runtime_error("--env-uniform-share requires --env-nee");
        if(environmentNee) {
            if(!opt.nee || scene.medium.enabled || !spectrum.first.empty() || opt.prefixDepth ||
               opt.directBound || opt.directBudget || opt.shadowRoulette || opt.pathSobol ||
               opt.strataShadow || opt.digitShift || emitterCV || guardCV || edgePilot ||
               !motionPath.empty() || !budgetPath.empty() ||
               clearSegments || auditClear || rounds || repeats || tileRounds)
                throw std::runtime_error("--env-nee requires ordinary RGB surface tracing without advanced sampling modes");
#ifdef RT_WITH_EMBREE
            if(primaryPacket || shadowPacket || shadowRow)
                throw std::runtime_error("--env-nee requires scalar tracing");
#endif
#ifdef RT_REPLAY
            throw std::runtime_error("--env-nee is unavailable for replay");
#endif
            if(!scene.hasEnv()) throw std::runtime_error("--env-nee requires an environment");
            const auto distributionStart=clock::now();
            std::vector<double> rgb;
            if(scene.envPixels.empty()) rgb={scene.envColor.x,scene.envColor.y,scene.envColor.z};
            else for(Vec pixel:scene.envPixels) { rgb.push_back(pixel.x); rgb.push_back(pixel.y); rgb.push_back(pixel.z); }
            environmentDistribution=std::make_unique<EnvironmentDistribution>(scene.envPixels.empty()?1:scene.envWidth,
                scene.envPixels.empty()?1:scene.envHeight,rgb,environmentUniformShare);
            environmentDistributionMs=ms(distributionStart,clock::now());
            environmentDistributionBytes=uint64_t(rgb.size()/3)*2*sizeof(double);
            opt.environmentDistribution=environmentDistribution.get();
        }
        if(!scene.photometryData.empty() && emitterCV)
            throw std::runtime_error("photometric profiles currently require direct area-light sampling without emitter CV");
        const bool spectralPair=!spectrum.second.empty();
        spectrum.validate(opt.maxDepth,opt.terminalNee,opt.prefixDepth);
        if(spectrum.count && !camera) camera=1; // reseed at each sample to match a separate render
        if(spectrum.count && paired) throw std::runtime_error("depth snapshots need per-sample camera seeds");
        if(spectralPair || spectrum.count) {
            if(!emissionPath.empty() || opt.rrDepth || opt.directBound || opt.directBudget ||
               opt.shadowRoulette || edgePilot || rounds || tileRounds || !budgetPath.empty())
                throw std::runtime_error("multiple spectral outputs require fixed sampling without AOVs or roulette");
#ifdef RT_WITH_EMBREE
            if(primaryPacket || shadowPacket)
                throw std::runtime_error("multiple spectral outputs require scalar rays");
#endif
#ifdef RT_REPLAY
            throw std::runtime_error("multiple spectral outputs unavailable for replay");
#endif
        }
        if(motionReseed && motionPath.empty()) throw std::runtime_error("--motion-reseed requires --motion");
        if(!motionPath.empty()) {
            if(!motionReseed && (motionPolicy=="samples" || motionPolicy=="bounded") && (!camera || spp>64 || opt.shadowRoulette>0))
                throw std::runtime_error("sample reuse requires per-sample camera seeds, <=64 spp and no shared shadow RNG");
#ifdef RT_REPLAY
            throw std::runtime_error("motion unavailable for capture replay");
#endif
#ifdef RT_WITH_EMBREE
            if(backend!="off") throw std::runtime_error("motion requires the custom BVH");
#endif
            if(motion::parsePolicy(motionPolicy)==MotionPolicy::Swept && !single8)
                throw std::runtime_error("fixed swept motion needs --single8");
            if(!compact || !eight || opt.brute || tileBvh || tileRounds || repeats || rounds || emitterCV ||
               edgePilot || clearSegments || opt.lightSampling==LightSampling::Grid || !emissionPath.empty() ||
               spectralPair || spectrum.count || profilePack || !budgetPath.empty() || scene.medium.enabled)
                throw std::runtime_error("--motion requires surface rendering with --single8 or plain --bvh8 --compact8");
        }
        if(!spectrum.first.empty()) {
            if(emitterCV || guardCV || !grid.empty())
                throw std::runtime_error("spectral transport does not support emitter control variates or media");
            scene.prepareSpectral(spectrum.first,opt.maxDepth,spectrum.second);
        }
        if(!emissionPath.empty() && (scene.medium.enabled || edgePilot || emitterCV || rounds))
            throw std::runtime_error("emission AOV requires surfaces without pilot, control variates, or capture rounds");
#ifdef RT_WITH_EMBREE
        if(!emissionPath.empty() && primaryPacket)
            throw std::runtime_error("emission AOV requires scalar primary rays");
#endif
#ifdef RT_REPLAY
        if(!emissionPath.empty()) throw std::runtime_error("emission AOV unavailable for replay");
#endif
        if(wide && opt.quantized) throw std::runtime_error("wide requires unquantized nodes");
        if((int(nearFirst)+int(adaptive)+int(nearestOnly)>1) || ((nearFirst || adaptive || nearestOnly || inlineLeaves || compact) && !eight) || (eight && (wide || opt.quantized)))
            throw std::runtime_error("Choose one ordering with BVH8; packing requires BVH8 without wide4 or quantization");
        scene.fold=fold;
        if(sphereMode && !avx) throw std::runtime_error("--sphere4 requires --avx2");
        if(binaryNear && (eight || wide || opt.brute)) throw std::runtime_error("--binary-near requires binary BVH traversal");
        if(reciprocal && !(avx && compact) && !binaryNear) throw std::runtime_error("--reciprocal requires --avx2 --compact8 or --binary-near");
        if(tileBvh && !compact) throw std::runtime_error("--tile-bvh4 requires --compact8");
        if(maskChildren && !eight) throw std::runtime_error("--mask-children requires --bvh8 or --avx2");
        if(bvhBuild.streamPack && (!compact || bvhBuild.packCost<0 || opt.brute))
            throw std::runtime_error("--stream-pack requires --single8 or --compact8 with --sah-pack");
        if(bvhBuild.packCost>=0 && !eight) throw std::runtime_error("--sah-pack requires --bvh8 or --avx2");
        if(interval8 && (!avx || !compact || tileBvh || tileRounds || opt.brute || rounds))
            throw std::runtime_error("--interval8 requires --avx2 --compact8 without tiled, brute or resident-bvh mode");
        scene.single8=single8;
        scene.interval8=interval8;
        scene.maskChildren=maskChildren;
        scene.binaryNear=binaryNear;
        scene.bvhBuild=bvhBuild;
        scene.tileBvh=tileBvh;
        scene.reciprocal=reciprocal;
        if(guardFaces && opt.brute) throw std::runtime_error("--guard-faces requires a BVH");
        scene.guardFaces=guardFaces;
        scene.cacheFaces=cacheFaces;
        scene.cacheLightGeometry=cacheLightGeometry;
        scene.sphereMode=sphereMode; scene.minLanes=minLanes;
        scene.sphereGuardThreshold=sphereGuardThreshold;
        scene.inlineLeaves=inlineLeaves; scene.compact=compact; scene.adaptive=adaptive; scene.nearestOnly=nearestOnly;
        scene.eight=eight; scene.avx=avx; scene.nearFirst=nearFirst;
        scene.sahBins=sahBins; scene.sah=sah; scene.wide=wide; scene.simd=simd && Scene::hasSimd();
        if((int(flat)+int(autoGrid)+int(viewGrid)>1) || ((flat || autoGrid || viewGrid) && grid.empty())) throw std::runtime_error("choose one walk with --density-grid");
        if(!grid.empty()) {
            if(!scene.medium.enabled) throw std::runtime_error("grid requires medium bounds");
            auto& rho=scene.medium.density;
            rho.resize(33*33*33);
            std::ifstream file(grid,std::ios::binary);
            if(!file.read(reinterpret_cast<char*>(rho.data()),rho.size()*sizeof(float)) || file.peek()!=EOF)
                throw std::runtime_error("expected 33^3 float32 density nodes");
        }
        if(opt.terminalNee && (!opt.nee || scene.medium.enabled || (scene.lights.empty() && !environmentNee)))
            throw std::runtime_error("terminal NEE requires surface transport with emitters and NEE");
#ifdef RT_WITH_EMBREE
        if((zSampler && primaryPacket) || (visibilityBits && (shadowPacket || shadowRow)))
            throw std::runtime_error("incompatible with deferred packet tracing");
#endif
        if((auditTile && !visibilityBits) || (visibilityBits && (!opt.nee || scene.medium.enabled)))
            throw std::runtime_error("visibility cache requires --visibility-bits and scalar surface NEE");
        if(zSampler && (camera!=6 || spp>16 || (spp&(spp-1)) || !opt.pathSobol || opt.sobolSlots!=28 ||
                       opt.pathSobolPacket || opt.digitShift || opt.prefixDepth || opt.rrAntithetic ||
                       edgePilot || !budgetPath.empty() || opt.strataShadow))
            throw std::runtime_error("--z-sampler requires fixed power-of-two 1..16 spp and scalar full Sobol");
        if(opt.pathSobol) {
            if(camera!=6 || spp>256 || scene.medium.enabled)
                throw std::runtime_error("--path-sobol requires --camera-sobol, <=256 spp, surfaces only");
        }
        if(opt.pathSobolPacket && (!opt.pathSobol || opt.digitShift))
            throw std::runtime_error("--path-sobol-packet requires path Sobol without digit shift");
        if(sobolProfile && !opt.pathSobolPacket)
            throw std::runtime_error("--sobol-packet-profile requires --path-sobol-packet");
        // AVX2 code is isolated in its own translation unit. Unsupported
        // machines keep the scalar sampler.
        opt.pathSobolPacket=opt.pathSobolPacket && Scene::hasAvx2();
#ifdef RT_WITH_EMBREE
        if(skipCustom && (backend=="off" || opt.quantized || eight || wide || cacheFaces || cacheLightGeometry || sah || fold || sphereMode))
            throw std::runtime_error("--embree-only requires Embree without custom BVH options");
#endif
        auto t0=clock::now();
        if(skipCustom) scene.prepareLights();
        else scene.build();
        scene.prefetch8=prefetch8;
        scene.history8=history8;
        if(grid8 && (interval8 || bvhCompare))
            throw std::runtime_error("--bvh-grid8 excludes interval and paired BVH modes");
        if((prefetch8 || localBVH || primaryQuad) && (!single8 || scene.compactNodes.empty() || !motionPath.empty()))
            throw std::runtime_error("local BVH and primary quads require --single8 and a static scene");
        if(primaryQuad && (!scene.avx || interval8 || scene.hasLinks() || !scene.opacityPixels.empty() ||
           scene.medium.enabled || camera || scene.aperture || regionEnabled || !budgetPath.empty() ||
           opt.hitAttributes!=HitAttributes::Path || scene.bvhStats.maxLeaf!=1))
            throw std::runtime_error("primary quads require AVX2, an opaque full frame and default pinhole sampling");
#ifdef RT_REPLAY
        if(primaryQuad) throw std::runtime_error("primary quads cannot replay");
#endif
#ifdef RT_WITH_EMBREE
        if(primaryQuad && backend!="off") throw std::runtime_error("primary quads require native BVH8");
#endif
        if(bvhCompare && (!repeats || taskCompare || taskHistory || !(hotBVH || primaryQuad)))
            throw std::runtime_error("--bvh-compare requires --resident and hot leaves or packets without task comparison/history");
#ifdef RT_REPLAY
        if(bvhCompare) throw std::runtime_error("BVH comparison cannot replay");
#endif
        if(localBVH) scene.clusterCompact();
        if(grid8) scene.packGrid8();
        if(hotBVH) scene.cacheLeafFaces(leanBVH);
        BranchTrial trial;
        if(branchAuto && (branchMask || taskCompare || regionEnabled || centerRaster ||
                          edgePilot || paired || spectrum.count || cameraSequenceCount || !budgetPath.empty()))
            throw std::runtime_error("--bvh-branch-auto requires a full static frame without forced mask, paired, pilot or budget modes");
#ifdef RT_REPLAY
        if(branchAuto) throw std::runtime_error("branch tuning cannot replay");
#endif
        if(branchAuto || branchMask) {
            if(!single8 || !localBVH || !motionPath.empty() || bvhCompare || !compact ||
               scene.compactNodes.empty() || !scene.intervalBounds || !scene.avx)
                throw std::runtime_error("--bvh-branch-mask requires AVX2 static --single8 --bvh-local or --bvh-lean");
            auto begin=clock::now();
            if(branchFaces && !leanBVH) throw std::runtime_error("--bvh-branch-faces requires --bvh-lean");
            scene.buildBranchSlabs(branchFaces);
            trial.build=ms(begin,clock::now());
        }
        if(occupancy8) {
            if(!leanBVH || bvhCompare || tileBvh || tileRounds)
                throw std::runtime_error("--bvh-occupancy requires static --single8 --bvh-lean without paired or tile BVHs");
            scene.leafMasks.reserve(scene.leanLeaves.size());
            for(const auto& leaf:scene.leanLeaves)
                scene.leafMasks.push_back(detail::makeLeafMask(leaf));
        }
        // In paired lean runs, use the previous full leaf cache as the control.
        if(leanBVH && bvhCompare) scene.cacheLeafFaces();
        double customMs=ms(t0,clock::now());
        if(tileRounds) {
            if(!compact || tileBvh || repeats || rounds || skipCustom)
                throw std::runtime_error("resident-tile requires compact8 without other resident modes or tile-bvh4");
            scene.makeTiledNodes();
        }
#ifdef RT_WITH_EMBREE
        if(shadowRow && !shadowPacket) throw std::runtime_error("--shadow-row requires --shadow-packet");
        if(shadowCoherent && !shadowPacket) throw std::runtime_error("--shadow-coherent requires --shadow-packet");
        if(shadowPacketFallback && (!shadowPacket || shadowPacketFallback>shadowPacket ||
                                    (shadowPacketFallback!=4 && shadowPacketFallback!=8)))
            throw std::runtime_error("--shadow-packet-fallback requires a matching packet width 4 or 8");
        if(primaryPacket && scene.aperture && scene.pupilShift)
            throw std::runtime_error("clipped pupils require scalar primary rays");
        if(primaryPacket || shadowPacket) {
            for(int width:{primaryPacket,shadowPacket})
                if(width!=0 && width!=4 && width!=8) throw std::runtime_error("expected packet width 4 or 8");
            if(backend=="off" || !opt.pathSobol || scene.medium.enabled || opt.eagerShadows)
                throw std::runtime_error("packets require Embree surface path Sobol without eager shadows");
        }
        auto embreeStart=clock::now();
        if(backend!="off") {
            if(backend!="native" && backend!="refine")
                throw std::runtime_error("expected --embree-mode native|refine|off");
            if(opt.brute || rounds || profilePack)
                throw std::runtime_error("Embree cannot be combined with brute or BVH profiling");
            if(emitterMode!="plane" && emitterMode!="split" && emitterMode!="all")
                throw std::runtime_error("expected --embree-emitters all|split|plane");
            scene.buildEmbree(backend=="refine",robust,emitterMode=="plane"?EmitterPolicy::Plane:
                              emitterMode=="split"?EmitterPolicy::Split:EmitterPolicy::All,sphereBvh,spherePad);
        } else if(robust || sphereBvh || spherePad!=0 || emitterMode!="all") {
            throw std::runtime_error("Embree options require an active Embree backend");
        }
        double embreeMs=ms(embreeStart,clock::now());
#endif
        if(lightCut && opt.lightSampling!=LightSampling::Tree)
            throw std::runtime_error("--light-cut requires --light-sampling tree");
        scene.cutRadiusRatio=lightCut;
        if(opt.lightSampling==LightSampling::Tree) scene.buildLightTree();
        if(opt.lightSampling==LightSampling::Grid) {
            if(scene.medium.enabled) throw std::runtime_error("emitter grid supports surfaces only");
            scene.buildEmitterGrid(gridFactor,gridFit);
        }
        if(!grid.empty()) scene.medium.buildGrid(!flat,autoGrid);
        if(viewGrid) viewEmpty=chooseGridForView(scene);
        size_t fullBytes=scene.nodes.size()*sizeof(Node);
        if(opt.quantized) scene.quantize();
        size_t activeBytes=opt.quantized ? scene.quantizedNodes.size()*sizeof(QuantizedNode)+sizeof(Box) : fullBytes;
        const size_t leafCacheBytes=leanBVH ? scene.leanLeaves.size()*sizeof(LeanLeaf) : scene.leafKeys.size()*sizeof(LeafKey)+scene.leafFaces.size()*sizeof(LeafFace);
        activeBytes+=scene.branchSlabs.capacity()*sizeof(BranchSlab);
        activeBytes+=leafCacheBytes+scene.leafMasks.size()*sizeof(LeafMask);
        activeBytes+=scene.gridNodes.size()*sizeof(Grid8)+scene.packed.size()*sizeof(Node8)+scene.compactNodes.size()*sizeof(Small8)+scene.tiledNodes.size()*sizeof(Tiled8);
        size_t reserved=scene.nodes.capacity()*sizeof(Node)+scene.packed.capacity()*sizeof(Node8)
            +scene.gridNodes.capacity()*sizeof(Grid8)+scene.compactNodes.capacity()*sizeof(Small8)+scene.tiledNodes.capacity()*sizeof(Tiled8)+scene.quantizedNodes.capacity()*sizeof(QuantizedNode);
        if(clearSegments) {
            scene.segments.build(scene);
            scene.segments.audit=auditClear;
        }
        if((gridFit || gridFactor!=1) && opt.lightSampling!=LightSampling::Grid)
            throw std::runtime_error("grid settings need grid light sampling");
        if(!budgetPath.empty() && (!guardCV || !opt.pathSobol || rounds))
            throw std::runtime_error("sample budget requires guard CV and path Sobol in single mode");
        const auto budget=readBudget(budgetPath,size_t(scene.width)*scene.height,spp);
        if(centerCamera && ((!centerTemporalSequenceBatch && spp!=1) ||
                            (centerTemporalSequenceBatch && spp!=int(cameraSequenceCount)) ||
                            scene.aperture!=0 || !budget.empty() || edgePilot || paired || opt.digitShift ||
                            (camera!=7 && camera!=8 && camera!=10 && camera!=11 && camera!=12 && camera!=13)))
            throw std::runtime_error("shared camera modes require a pinhole camera and an unambiguous camera sampler");
        if(centerTemporalRasterBatch && (spectralPair || spectrum.count || !emissionPath.empty() ||
                                         !denoiseAovPath.empty() || !motionPath.empty()))
            throw std::runtime_error("shared Sobol raster range does not support auxiliary outputs or motion rendering");
        centerRasterRoi=centerRaster && (regionEnabled || centerRasterAuto);
#ifdef RT_WITH_EMBREE
        if(centerRaster && primaryPacket)
            throw std::runtime_error("camera-center-raster cannot use Embree primary packets");
#endif
        if(opt.strataShadow && !(opt.shadowRoulette>0))
            throw std::runtime_error("strata shadow requires a positive shadow roulette threshold");
        if((opt.digitShift || opt.strataShadow) && (!opt.pathSobol || spp>16 ||
           std::any_of(budget.begin(),budget.end(),[](auto n){return n>16;})))
            throw std::runtime_error("short strata require path Sobol and at most 16 spp per pixel");
        if(opt.prefixDepth && (opt.prefixDepth<1 || opt.prefixDepth>3 || opt.prefixDepth>=opt.maxDepth ||
           !opt.pathSobol || spp%2 || opt.directBound || opt.directBudget ||
           std::any_of(budget.begin(),budget.end(),[](auto n){return n%2;})))
            throw std::runtime_error("prefix requires even path Sobol counts and depth 1..3 below max");
        if(edgePilot && (camera!=2 || emitterCV || opt.prefixDepth || opt.directBound ||
                         opt.directBudget || rounds || paired || opt.shadowRoulette>0))
            throw std::runtime_error("Edge pilot needs plain camera strata");
#ifdef RT_WITH_EMBREE
        if(edgePilot==21 && (primaryPacket || shadowPacket))
            throw std::runtime_error("Strata pilot requires scalar path evaluation");
        if(edgePilot && shadowRow) throw std::runtime_error("Edge pilot cannot queue shadow rows");
#endif
#ifdef RT_REPLAY
        if(edgePilot) throw std::runtime_error("Edge pilot not supported for capture replay");
#endif
        EmitterControls controls;
        auto cvStart=clock::now();
        if(emitterCV) controls.build(scene,guardCV,guardBvh,false,guardFraction);
        auto t1=clock::now();
        std::vector<double> packTimes;
        if(profilePack && sphereMode && scene.avx) {
            for(int trial=0;trial<21;trial++) {
                auto start=clock::now();
                scene.packSpheres();
                packTimes.push_back(ms(start,clock::now()));
            }
            std::sort(packTimes.begin(),packTimes.end());
        }
        CameraFrame cachedCameraFrame;
        double cameraFrameMs=0;
        if(cacheCameraFrame) {
            auto start=clock::now();
            cachedCameraFrame=makeCameraFrame(scene);
            cameraFrameMs=ms(start,clock::now());
        }
        auto renderStart=clock::now();
        CpuPrimaryBuffer cpuPrimaryBuffer;
        std::string cpuPrimaryFallbackReason;
        bool useCpuPrimaryRaster=false;
        double cpuPrimarySetupMs=0;
        uint64_t cpuPrimaryGateProbes=0,cpuPrimaryGateHits=0;
        size_t cpuPrimaryGateProjectedCandidates=0,cpuPrimaryGatePrimitiveLimit=0;
        std::vector<Vec> pixels(size_t(scene.width)*scene.height); Stats stats;
        double maxPixelBound=0;
        uint64_t primaryRasterTests=0,primaryRasterFallbacks=0;
#ifdef RT_REPLAY
        if(sphereMode) throw std::runtime_error("shape replay requires scalar leaves");
#endif
        std::ostringstream timings,tileTimings;
        struct alignas(64) Result { Stats counters; double bound=0; uint64_t primaryRasterTests=0,primaryRasterFallbacks=0; };
        std::vector<Result> results(workers);
        const int tileWidth=tile?tile:scene.width;
        const int tileHeight=tile?tile:1;
        const int tileColumns=(scene.width+tileWidth-1)/tileWidth;
        const int tileRows=(scene.height+tileHeight-1)/tileHeight;
        const int tileCount=tileColumns*tileRows;
        if((taskDynamic || taskAssist || taskHistory) && (!tile || taskChunk!=1))
            throw std::runtime_error("task policies require --tile 16 or 32 and default chunk");
        if(taskHistory && (!motionPath.empty() || edgePilot || centerTemporalRasterBatch))
            throw std::runtime_error("task history requires fixed-camera passes");
        TileSchedule schedule(tileCount,tileHeight,tileColumns,scene.height,workers,taskChunk,
                              taskDynamic,taskAssist,taskHistory);
        if(taskCompare && (!repeats || !motionPath.empty()))
            throw std::runtime_error("task comparison requires --resident with a fixed scene");
        if(taskPE && taskAuto) throw std::runtime_error("choose one hybrid placement mode");
        if((taskPE || taskAuto || taskSplit) && (!tile || taskChunk!=1 || taskDynamic || taskAssist || taskHistory))
            throw std::runtime_error("use --task-pe or --task-split with --tile and no other scheduling policy");
        WorkerPlacement placement(taskPE ? workers : taskAuto ? 1 : 0);
        if((taskPE || taskAuto) && placement.masks.empty())
            std::cerr<<"No usable hybrid topology, using unpinned equal weights\n";
        if(taskAuto) schedule.configure(taskSplit,{},placement.fastMask,WorkerPlacement::currentWeight);
        else schedule.configure(taskSplit,placement.weights);
        TileSchedule* activeSchedule=&schedule;
        std::ostringstream controlTimes;
        double firstDrawMs=0;
        std::vector<Vec> secondPixels(spectralPair ? pixels.size() : 0);
        std::vector<std::vector<Vec>> depthPixels(spectrum.count);
        for(auto& image:depthPixels) image.resize(pixels.size());
        std::vector<Vec> emissionPixels(emissionPath.empty() ? 0 : pixels.size());
        std::vector<Vec> denoiseAlbedo(denoiseAovPath.empty()?0:pixels.size()),denoiseNormal(denoiseAovPath.empty()?0:pixels.size());
        std::vector<Vec> preview(edgePilot ? pixels.size() : 0);
        std::vector<unsigned char> varied(edgePilot==21 ? pixels.size() : 0);
        bool pilot=false;
        auto homogeneous=[&](size_t i) {
            auto same=[&](size_t j) {
                Vec d=preview[i]-preview[j];
                return std::abs(d.x)<1e-5 && std::abs(d.y)<1e-5 && std::abs(d.z)<1e-5;
            };
            size_t w=scene.width;
            if(edgePilot==21 && varied[i]) return false;
            if(edgePilot==26) {
                if(i%w<4 || i%w+4>=w || i<4*w || i+4*w>=preview.size()) return false;
                for(size_t j=2;j<=4;j++)
                    if(!same(i-j) || !same(i+j) || !same(i-j*w) || !same(i+j*w)) return false;
            }
            return same(i-1) && same(i+1) && same(i-w) && same(i+w) &&
                   (edgePilot==4 || (same(i-w-1) && same(i-w+1) && same(i+w-1) && same(i+w+1)));
        };
        motion::PixelReuse motionCache;
        auto poolStart=clock::now();
        const unsigned transportCount=transport::layerCount(scene.lights.size());
        if(transport::selection()==transport::mix && scene.medium.enabled)
            throw std::runtime_error("light/lobe capture requires surface transport");
        std::vector<std::vector<Vec>> transportPixels(transportCount);
        if(transportCount) {
            if(regionEnabled || !motionPath.empty() || cameraSequenceCount || !spectrum.first.empty() ||
               spectralPair || emitterCV || edgePilot || rounds || repeats || tileRounds)
                throw std::runtime_error("transport layers require a single full RGB frame");
#ifdef RT_WITH_EMBREE
            if(primaryPacket || shadowPacket || shadowRow)
                throw std::runtime_error("transport layers require scalar tracing");
#endif
            for(auto& layer:transportPixels) layer.resize(pixels.size());
        }
        std::vector<int> probeTiles;
        int jobCount=tileCount;
        auto renderRows=[&](int worker,Options opt) {
            WorkerPin pin(taskPE && activeSchedule==&schedule && !placement.masks.empty() ? placement.masks[worker] : 0);
            std::vector<Vec> transportSums(transportCount);
            Stats stats;
            std::unique_ptr<VisibilityTile> visibility;
            if(visibilityBits) {
                visibility=std::make_unique<VisibilityTile>();
                visibility->bits=visibilityBits;
                visibility->audit=auditTile;
                opt.visibilityTile=visibility.get();
            }
            uint64_t primaryRasterTests=0,primaryRasterFallbacks=0;
            stats.movingPrimitives=motionCache.watch;
            std::array<Vec,64> captured;
            size_t stored=0;
            std::vector<Vec> snapshots(spectrum.count ? opt.maxDepth+1 : 0);
            if(spectrum.tails) opt.depthEnergy=snapshots.data();
            else if(spectrum.count) opt.depthSnapshots=snapshots.data();
            double maxPixelBound=0;
            PathSobolCache sobolCache;
            sobolCache.profile=sobolProfile;
            opt.sobolCache=opt.pathSobolPacket ? &sobolCache : nullptr;
#ifdef RT_WITH_EMBREE
            std::vector<Vec> rowLight(shadowRow ? scene.width : 0);
            PendingShadows pending;
            pending.width=unsigned(shadowPacket);
            pending.scalarBelow=unsigned(shadowPacketFallback);
            pending.coherent=shadowCoherent;
            opt.pending=shadowPacket?&pending:nullptr;
            Ray cameraRays[8];
            Hit primaryHits[8];
            Rng saved[8]={Rng(0),Rng(0),Rng(0),Rng(0),Rng(0),Rng(0),Rng(0),Rng(0)};
#endif
            Hit quadHits[4];
            Ray quadRays[4];
            auto& tasks=*activeSchedule;
            for(auto job=tasks.next(worker);job.task<jobCount;job=tasks.next(worker)) {
              if(visibility) visibility->reset();
              const int task=probeTiles.empty()?job.task:probeTiles[job.task];
              // Keep prediction local to this job, independent of worker order.
              unsigned skipGroups=0;
              bool packetGroup=false;
              const int x0=(task%tileColumns)*tileWidth;
              const int x1=std::min(scene.width,x0+tileWidth);
              const int y0=(task/tileColumns)*tileHeight;
              const int y1=std::min(scene.height,y0+job.limit);
              for(int y=y0+job.first;y<y1;++y) {
               for(int x=x0;x<x1;++x) {
                size_t index=size_t(y)*scene.width+x;
                if(regionEnabled && (x<regionX || y<regionY ||
                   x>=regionX+regionWidth || y>=regionY+regionHeight)) continue;
                if(!motionCache.active.empty()) {
                    if(!motionCache.active[index]) continue;
                    stats.touchedMoving=false;
                }
#ifdef RT_WITH_EMBREE
                if(shadowRow) pending.sink=&rowLight[x];
#endif
                if(edgePilot && !pilot && x>0 && y>0 && x+1<scene.width &&
                   y+1<scene.height && homogeneous(index)) {
                    pixels[index]=preview[index];
                    continue;
                }
                // An independent deterministic stream per pixel keeps comparisons aligned.
                if(opt.sobolCache) {
                    sobolCache.valid=0;
                    sobolCache.block=~uint32_t(0);
                }
                Rng rng(seed ^ ((uint64_t(index)+1)*0xd2b74407b1ce6e93ULL));
                uint32_t pathKey=(camera || opt.rrAntithetic)
                    ? camera2d::cameraHash(uint32_t(index)^camera2d::cameraHash(uint32_t(seed))) : 0;
                std::optional<Rng> shadowRng;
                if(opt.shadowRoulette>0)
                    shadowRng.emplace(seed ^ 0xa0761d6478bd642fULL ^ ((uint64_t(index)+1)*0xd2b74407b1ce6e93ULL));
                auto cv=controls.at(index);
                int covered=0;
                if(spectrum.tails) std::fill(snapshots.begin(),snapshots.end(),Vec{});
                std::fill(transportSums.begin(),transportSums.end(),Vec{});
                if(transportCount) opt.transportLayers=transportSums.data();
                std::array<Vec,4> depthSums{};
                Vec sum{},emissionSum{},secondSum{},albedoSum{},normalSum{}; double boundBefore=stats.omittedBound;
                double second=0;
                const int pixelSpp=!probeTiles.empty()?1:pilot ? (edgePilot==21 ? 4 : 1)
                    : camera==13 ? 1 : (budget.empty()?spp:budget[index]);
                opt.prefixCount=pixelSpp/2;
                const bool capture=stats.movingPrimitives && !motionCache.samples.empty();
                auto* cache=capture ? nullptr : motionCache.lookup(index);
                uint64_t movingMask=0;
                size_t fixedIndex=0;
                double dx=0,dy=0; int side=int(std::sqrt(pixelSpp));
                for(int k=0;k<pixelSpp;++k) {
                    uint64_t sampleSeed=seed;
                    if(camera==12 || camera==13) {
                        const uint64_t passIndex=camera==13
                            ?uint64_t(cameraSequencePass-cameraSequenceIndex):uint64_t(k);
                        sampleSeed=seed+passIndex;
                        pathKey=camera2d::cameraHash(uint32_t(index)^camera2d::cameraHash(uint32_t(sampleSeed)));
                    }
                    if(opt.rrAntithetic) { opt.sampleId=uint32_t(k); opt.scramble=pathKey; }
                    if(camera) {
                        const uint64_t rngSampleIndex=(camera==12 || camera==13) ? 0 : uint64_t(k);
                        rng=Rng(sampleSeed ^ ((uint64_t(index)+1)*0xd2b74407b1ce6e93ULL)
                                          ^ ((rngSampleIndex+1)*0x9e3779b97f4a7c15ULL));
                        double u=rng.uniform(),v=rng.uniform();
                        uint32_t key=pathKey;
                        opt.sampleId=(camera==12 || camera==13)?0:uint32_t(k); opt.scramble=key;
                        if(zSampler) {
                            // 16 pixels x at most 16 samples exhaust the 8-bit path directions.
                            // Randomized child permutations preserve each 2x2 quadrant.
                            key=camera2d::cameraHash(uint32_t(sampleSeed)^camera2d::cameraHash(
                                uint32_t(y/4)*uint32_t((scene.width+3)/4)+uint32_t(x/4)));
                            uint32_t parent=((x&2)>>1)|(y&2), child=(x&1)|((y&1)<<1);
                            uint32_t rank=((parent^(key&3u))<<2)|(child^(camera2d::cameraHash(key+parent)&3u));
                            key=camera2d::cameraHash(key^0xad48736bu);
                            opt.sampleId=rank*uint32_t(spp)+uint32_t(k);
                            opt.scramble=key;
                            dx=(camera2d::cameraSobol(opt.sampleId,0,key)+.5)/8388608.;
                            dy=(camera2d::cameraSobol(opt.sampleId,1,key)+.5)/8388608.;
                        }
                        else if(camera==7) { dx=dy=.5; }
                        else if(camera==8 || camera==10 || camera==11) { dx=sharedCameraX; dy=sharedCameraY; }
                        else if(camera==12 || camera==13) {
                            const uint32_t sequenceIndex=camera==13
                                ?cameraSequencePass:cameraSequenceIndex+uint32_t(k);
                            const uint32_t sequenceKey=camera2d::cameraHash(
                                uint32_t(cameraSequenceKey)^camera2d::cameraHash(uint32_t(cameraSequenceKey>>32)));
                            dx=(camera2d::cameraSobol(sequenceIndex,0,sequenceKey)+.5)/8388608.;
                            dy=(camera2d::cameraSobol(sequenceIndex,1,sequenceKey)+.5)/8388608.;
                        }
                        else if(opt.digitShift) {
                            dx=(camera2d::cameraShift(k,0,key)+.5)/8388608.;
                            dy=(camera2d::cameraShift(k,1,key)+.5)/8388608.;
                        } else if(camera==6 && pixelSpp<=8388608) {
                            dx=(camera2d::cameraSobol(k,0,key)+.5)/8388608.;
                            dy=(camera2d::cameraSobol(k,1,key)+.5)/8388608.;
                        } else if((camera==4 || camera==5) && side<=64 && side*side==pixelSpp) {
                            dx=(camera2d::cameraBin(k,side,0,camera==5,key)+u)/pixelSpp;
                            dy=(camera2d::cameraBin(k,side,1,camera==5,key)+v)/pixelSpp;
                        } else if(camera==3 && (k&1)) { dx=1-dx; dy=1-dy; }
                        else if(camera==2 && side*side==pixelSpp) { dx=(k%side+u)/side; dy=(k/side+v)/side; }
                        else { dx=u; dy=v; }
                    } else if(paired && (k&1)) { dx=1-dx; dy=1-dy; }
                    else { dx=rng.uniform(); dy=rng.uniform(); }
                    // Camera pairs still need the preceding sample's dx/dy.
                    // Always reproduce them, and accumulate in the original order.
                    if(capture || cache) {
                        if(capture) stats.touchedMoving=false;
                        else if(!(cache->movingMask&(uint64_t(1)<<k))) {
                            sum=sum+cache->fixed[fixedIndex++];
                            continue;
                        }
                    }
                    if(pilot && edgePilot>=23) {
                        dx=(((unsigned(x)+3u*unsigned(y))&7u)+.5)*.125;
                        dy=(((unsigned(y)+3u*unsigned(x))&7u)+.5)*.125;
                    } else if(pilot && edgePilot!=21) dx=dy=.5;
                    if(cv) covered+=cv->contains(dx,dy);
                    double lensU=-1,lensV=-1;
                    if(scene.aperture>0) { lensU=rng.uniform(); lensV=rng.uniform(); }
                    const int quadLane=(x-x0)%4;
                    if(primaryQuad && k==0 && !quadLane) {
                        packetGroup=x+4<=x1;
                        if(packetGroup && skipGroups) {
                            --skipGroups;
                            ++stats.quadBypass;
                            packetGroup=false;
                        }
                    }
                    const bool inQuad=packetGroup && k==0;
                    Ray ray=inQuad && quadLane ? quadRays[quadLane] :
                            cacheCameraFrame ? cameraRay(cachedCameraFrame,x+dx,y+dy,lensU,lensV)
                                             : cameraRay(scene,x+dx,y+dy,lensU,lensV);
                    ++stats.primary;
                    if(ray.hi<ray.lo) continue; // stopped pupil samples still count in pixelSpp
#ifdef RT_WITH_EMBREE
                    if(primaryPacket) {
                        int lane=k%primaryPacket;
                        cameraRays[lane]=ray;
                        saved[lane]=rng;
                        if(lane+1<primaryPacket && k+1<pixelSpp) continue;
                        scene.queryBatch(cameraRays,primaryHits,lane+1,primaryPacket,true,false,stats);
                        ++stats.cameraPackets;
                        for(int j=0;j<=lane;++j) {
                            opt.sampleId=k-lane+j;
                            opt.firstHit=&primaryHits[j];
                            sum=sum+traceWithPrimaryHit(scene,cameraRays[j],saved[j],opt,stats,shadowRng ? &*shadowRng : nullptr);
                        }
                        opt.firstHit=nullptr;
                        continue;
                    }
#endif
                    Hit rasterHit;
                    bool useRasterHit=false;
                    // First sample only. Later samples depend on the path RNG.
                    // Tile/row tails and all secondary rays use normal traversal.
                    if(inQuad) {
                        if(!quadLane) {
                            quadRays[0]=ray;
                            for(int j=1;j<4;++j) {
                                Rng other(seed ^ ((uint64_t(index)+j+1)*0xd2b74407b1ce6e93ULL));
                                double u=other.uniform(),v=other.uniform();
                                quadRays[j]=cacheCameraFrame ? cameraRay(cachedCameraFrame,x+j+u,y+v)
                                                         : cameraRay(scene,x+j+u,y+v);
                            }
                            auto before=stats.quadNodes, savedGroups=stats.quadSaved;
                            scene.primaryQuad(quadRays,quadHits,stats);
                            // A short shared prefix or only full BVH8 nodes
                            // makes the 4-ray transpose unlikely to pay off.
                            if(autoQuad && (stats.quadNodes-before<8 || stats.quadSaved==savedGroups))
                                skipGroups=7;
                        }
                        opt.firstHit=&quadHits[quadLane];
                        useRasterHit=true;
                    } else if(useCpuPrimaryRaster) {
                        const size_t candidateIndex=size_t(y-cpuPrimaryBuffer.y0)*cpuPrimaryBuffer.width+
                                                    size_t(x-cpuPrimaryBuffer.x0);
                        const CpuPrimaryPixel& candidate=cpuPrimaryBuffer.pixels[candidateIndex];
                        bool fallback=candidate.ambiguous;
                        if(!fallback && candidate.primitive>=0) {
                            ++primaryRasterTests;
                            useRasterHit=intersectCpuPrimaryCandidate(scene,ray,candidate.primitive,rasterHit);
                            fallback=!useRasterHit;
                        } else if(!fallback) {
                            // A clear raster miss is exact for a supported, fully preflighted scene.
                            useRasterHit=true;
                        }
                        if(fallback) {
                            ++primaryRasterFallbacks;
                            scene.intersect(ray,rasterHit,stats,opt.brute,false,HitAttributes::Full);
                            useRasterHit=true;
                        }
                        if(useRasterHit) opt.firstHit=&rasterHit;
                    }
                    Vec sampleEmission{},sampleSecond{};
                    PrimaryDenoiseGuide guide;
                    opt.primaryDenoiseGuide=denoiseAovPath.empty()?nullptr:&guide;
                    Vec sample=useRasterHit
                        ? traceWithPrimaryHit(scene,ray,rng,opt,stats,shadowRng ? &*shadowRng : nullptr,
                                              emissionPath.empty() ? nullptr : &sampleEmission,
                                              spectralPair ? &sampleSecond : nullptr)
                        : trace(scene,ray,rng,opt,stats,shadowRng ? &*shadowRng : nullptr,
                                emissionPath.empty() ? nullptr : &sampleEmission,
                                spectralPair ? &sampleSecond : nullptr);
                    opt.firstHit=nullptr;
                    if(!denoiseAovPath.empty()) { albedoSum=albedoSum+guide.albedo; normalSum=normalSum+guide.normal; }
                    if(capture) {
                        captured[k]=sample;
                        if(stats.touchedMoving) movingMask|=uint64_t(1)<<k;
                    }
                    if(spectralPair) secondSum=secondSum+sampleSecond;
                    if(opt.depthSnapshots)
                        for(unsigned j=0;j<spectrum.count;++j)
                            depthSums[j]=depthSums[j]+snapshots[spectrum.depths[j]];
                    if(!emissionPath.empty()) emissionSum=emissionSum+sampleEmission;
                    if(pilot && edgePilot==21) second+=dot(sample,sample);
                    sum=sum+sample;
                }
#ifdef RT_WITH_EMBREE
                if(shadowPacket && !shadowRow) {
                    pending.flush(scene,stats);
                    sum=sum+pending.sum;
                    pending.sum={};
                }
#endif
                if(pilot) {
                    Vec c=sum/double(pixelSpp);
                    preview[index]=c;
                    if(edgePilot==21) varied[index]=second-4*dot(c,c)>1e-5;
                    continue;
                }
                pixels[index]=sum/double(pixelSpp);
                for(unsigned k=0;k<transportCount;++k)
                    transportPixels[k][index]=transportSums[k]/double(pixelSpp);
                if(!denoiseAovPath.empty()) { denoiseAlbedo[index]=albedoSum/double(pixelSpp); denoiseNormal[index]=normalSum/double(pixelSpp); }
                if(stats.movingPrimitives) {
                    motionCache.active[index]=capture ? movingMask!=0 : stats.touchedMoving;
                    if(capture && movingMask) stored+=motionCache.admit(index,captured.data(),pixelSpp,movingMask);
                }
                if(spectralPair) secondPixels[index]=secondSum/double(pixelSpp);
                if(spectrum.tails) {
                    Vec suffix{};
                    int depth=opt.maxDepth;
                    for(unsigned j=spectrum.count;j>0;--j) {
                        while(depth>spectrum.depths[j-1]) suffix=suffix+snapshots[depth--];
                        depthSums[j-1]=suffix;
                    }
                }
                for(unsigned j=0;j<spectrum.count;++j)
                    depthPixels[j][index]=depthSums[j]/double(pixelSpp);
                if(!emissionPath.empty()) emissionPixels[index]=emissionSum/double(pixelSpp);
                if(cv) pixels[index]=pixels[index]+cv->color*(cv->area-double(covered)/pixelSpp);
                maxPixelBound=std::max(maxPixelBound,(stats.omittedBound-boundBefore)/pixelSpp);
               }
#ifdef RT_WITH_EMBREE
               if(shadowRow && !pilot) {
                   pending.flush(scene,stats);
                   size_t row=size_t(y)*scene.width;
                   for(int i=x0;i<x1;i++) {
                       int count=budget.empty()?spp:budget[row+i];
                       pixels[row+i]=pixels[row+i]+rowLight[i]/double(count);
                       rowLight[i]={};
                   }
               }
#endif
              }
              tasks.complete(worker,job.task);
            }
            if(stats.movingPrimitives && !motionCache.samples.empty()) motionCache.storedByWorker[worker]=stored;
            stats.sobolPackets=sobolCache.packets;
            stats.sobolUsedLanes=sobolCache.usedLanes;
            results[worker]={stats,maxPixelBound,primaryRasterTests,primaryRasterFallbacks};
        };
        FrameWorkers pool(workers,[&](int id){ renderRows(id,opt); });
        double workerSetup=ms(poolStart,clock::now());
        if(centerRaster && !centerTemporalRasterBatch) {
            auto preparationStart=clock::now();
            const CpuPrimaryRegion region=regionEnabled
                ?CpuPrimaryRegion{regionX,regionY,regionWidth,regionHeight}
                :CpuPrimaryRegion{0,0,scene.width,scene.height};
            const bool useProjectedCandidates=centerRasterRoi || centerRasterAuto;
            if(centerRasterAuto) {
                const uint64_t regionPixels=uint64_t(region.width)*uint64_t(region.height);
                cpuPrimaryGatePrimitiveLimit=size_t(regionPixels/4);
                if(regionPixels<1024) {
                    cpuPrimaryFallbackReason="raster gate: region has fewer than 1024 pixels";
                } else if(scene.primitives.size()>cpuPrimaryGatePrimitiveLimit) {
                    cpuPrimaryFallbackReason="raster gate: scene primitive count exceeds one quarter of region pixels";
                } else {
                    const CameraFrame probeFrame=makeCameraFrame(scene);
                    const int probeWidth=std::min(8,region.width),probeHeight=std::min(8,region.height);
                    for(int j=0;j<probeHeight;j++) for(int i=0;i<probeWidth;i++) {
                        const int x=region.x+std::min(region.width-1,int((i+.5)*region.width/probeWidth));
                        const int y=region.y+std::min(region.height-1,int((j+.5)*region.height/probeHeight));
                        const Ray ray=cameraRay(probeFrame,x+sharedCameraX,y+sharedCameraY);
                        Hit hit; Stats probeStats;
                        ++cpuPrimaryGateProbes;
                        if(scene.intersect(ray,hit,probeStats,false,false,HitAttributes::Path))
                            ++cpuPrimaryGateHits;
                    }
                    if(cpuPrimaryGateHits*4<cpuPrimaryGateProbes) {
                        cpuPrimaryFallbackReason="raster gate: 8x8 coverage probes hit fewer than 25 percent";
                    } else {
                        useCpuPrimaryRaster=buildCpuPrimaryBuffer(
                            scene,cpuPrimaryBuffer,true,&cpuPrimaryFallbackReason,
                            useProjectedCandidates?&region:nullptr,!useProjectedCandidates,
                            sharedCameraX,sharedCameraY,cpuPrimaryGatePrimitiveLimit);
                        cpuPrimaryGateProjectedCandidates=cpuPrimaryBuffer.geometryPrimitivesScanned;
                    }
                }
            } else {
                useCpuPrimaryRaster=buildCpuPrimaryBuffer(
                    scene,cpuPrimaryBuffer,true,&cpuPrimaryFallbackReason,
                    centerRasterRoi?&region:nullptr,!centerRasterRoi,
                    (camera==8 || camera==10 || camera==11)?sharedCameraX:.5,
                    (camera==8 || camera==10 || camera==11)?sharedCameraY:.5);
            }
            cpuPrimarySetupMs=ms(preparationStart,clock::now());
            renderStart=preparationStart;
            if(centerRasterAuto && !useCpuPrimaryRaster) {
                // Fall back to the reference loop itself, without leaving a
                // per-pixel raster-path branch in an all-BVH auto-gated frame.
                centerRaster=false;
                centerRasterRoi=false;
            }
            if(!useCpuPrimaryRaster)
                std::cerr<<"camera-center raster fell back to BVH: "<<cpuPrimaryFallbackReason<<"\n";
        }
        auto runPass=[&]() {
            activeSchedule->begin();
            primaryRasterTests=primaryRasterFallbacks=0;
            pool.draw();
            activeSchedule->finish();
            for(const auto& result:results) {
                stats.accumulate(result.counters);
                maxPixelBound=std::max(maxPixelBound,result.bound);
                primaryRasterTests+=result.primaryRasterTests;
                primaryRasterFallbacks+=result.primaryRasterFallbacks;
            }
        };
        auto draw=[&]() {
            stats={}; maxPixelBound=0; primaryRasterTests=primaryRasterFallbacks=0;
            if(centerTemporalRasterBatch) {
                std::vector<Vec> passSum(pixels.size());
                Stats totalStats;
                uint64_t totalRasterTests=0,totalRasterFallbacks=0,totalBvhNodes=0,totalPrimitivesScanned=0;
                size_t maxCandidateBytes=0,maxScratchBytes=0;
                double totalSetupMs=0;
                bool allRaster=true;
                renderStart=clock::now();
                const CpuPrimaryRegion region=regionEnabled
                    ?CpuPrimaryRegion{regionX,regionY,regionWidth,regionHeight}
                    :CpuPrimaryRegion{0,0,scene.width,scene.height};
                const uint32_t sequenceKey=camera2d::cameraHash(
                    uint32_t(cameraSequenceKey)^camera2d::cameraHash(uint32_t(cameraSequenceKey>>32)));
                for(uint32_t passIndex=0;passIndex<cameraSequenceCount;++passIndex) {
                    cameraSequencePass=cameraSequenceIndex+passIndex;
                    sharedCameraX=(camera2d::cameraSobol(cameraSequencePass,0,sequenceKey)+.5)/8388608.;
                    sharedCameraY=(camera2d::cameraSobol(cameraSequencePass,1,sequenceKey)+.5)/8388608.;
                    auto preparationStart=clock::now();
                    cpuPrimaryBuffer=CpuPrimaryBuffer{};
                    cpuPrimaryFallbackReason.clear();
                    useCpuPrimaryRaster=buildCpuPrimaryBuffer(
                        scene,cpuPrimaryBuffer,true,&cpuPrimaryFallbackReason,
                        centerRasterRoi?&region:nullptr,!centerRasterRoi,sharedCameraX,sharedCameraY);
                    totalSetupMs+=ms(preparationStart,clock::now());
                    maxCandidateBytes=std::max(maxCandidateBytes,cpuPrimaryBuffer.candidateBytes);
                    maxScratchBytes=std::max(maxScratchBytes,cpuPrimaryBuffer.peakScratchBytes);
                    totalBvhNodes+=cpuPrimaryBuffer.bvhNodesVisited;
                    totalPrimitivesScanned+=cpuPrimaryBuffer.geometryPrimitivesScanned;
                    allRaster=allRaster && useCpuPrimaryRaster;
                    stats={}; maxPixelBound=0;
                    runPass();
                    totalStats.accumulate(stats);
                    totalRasterTests+=primaryRasterTests;
                    totalRasterFallbacks+=primaryRasterFallbacks;
                    for(size_t pixel=0;pixel<pixels.size();++pixel) passSum[pixel]=passSum[pixel]+pixels[pixel];
                    CpuPrimaryBuffer released;
                    cpuPrimaryBuffer=std::move(released);
                }
                for(size_t pixel=0;pixel<pixels.size();++pixel)
                    pixels[pixel]=passSum[pixel]/double(cameraSequenceCount);
                stats=totalStats;
                primaryRasterTests=totalRasterTests;
                primaryRasterFallbacks=totalRasterFallbacks;
                cpuPrimarySetupMs=totalSetupMs;
                cpuPrimaryBuffer.candidateBytes=maxCandidateBytes;
                cpuPrimaryBuffer.peakScratchBytes=maxScratchBytes;
                cpuPrimaryBuffer.bvhNodesVisited=totalBvhNodes;
                cpuPrimaryBuffer.geometryPrimitivesScanned=totalPrimitivesScanned;
                useCpuPrimaryRaster=allRaster;
                return;
            }
            if(edgePilot) {
                pilot=true;
                runPass();
                pilot=false;
            }
            runPass();
        };
        if(branchAuto) {
            auto start=clock::now();
            const size_t slabBytes=scene.branchSlabs.capacity()*sizeof(BranchSlab);
            probeTiles=branchProbes(tileCount,tileWidth*tileHeight);
            std::vector<BranchSlab> hidden;
            if(!scene.branchSlabs.empty() && probeTiles.size()>=size_t(workers)) {
                trial.tiles=jobCount=int(probeTiles.size());
                TileSchedule sample(jobCount,tileHeight,jobCount,tileHeight,workers,1,false,false,false);
                activeSchedule=&sample;
                std::vector<Vec> reference;
                reference.reserve(size_t(jobCount)*tileWidth*tileHeight);
                auto probe=[&](bool mask,bool capture) {
                    // The pool is idle here. Swapping the sidecar changes
                    // traversal without rebuilding or copying any BVH nodes.
                    if(mask!=!scene.branchSlabs.empty()) scene.branchSlabs.swap(hidden);
                    auto begin=clock::now();
                    runPass();
                    double elapsed=ms(begin,clock::now());
                    size_t pos=0;
                    for(int task:probeTiles) {
                        int x0=task%tileColumns*tileWidth,y0=task/tileColumns*tileHeight;
                        for(int y=y0;y<std::min(scene.height,y0+tileHeight);++y)
                            for(int x=x0;x<std::min(scene.width,x0+tileWidth);++x) {
                                Vec v=pixels[size_t(y)*scene.width+x];
                                if(capture) reference.push_back(v);
                                else {
                                    auto r=reference[pos++];
                                    if(v.x!=r.x || v.y!=r.y || v.z!=r.z) trial.equal=false;
                                }
                            }
                    }
                    return elapsed;
                };
                probe(false,true);
                probe(true,false);
                for(int i=0;i<4;++i) {
                    bool first=i==1 || i==2;
                    for(bool mask:{first,!first})
                        (mask?trial.masked:trial.simd)[i]=probe(mask,false);
                }
                activeSchedule=&schedule;
                branchMask=trial.choose();
            }
            if(branchMask && scene.branchSlabs.empty()) scene.branchSlabs.swap(hidden);
            if(!branchMask) {
                std::vector<BranchSlab>().swap(scene.branchSlabs);
                activeBytes-=slabBytes;
            }
            std::vector<BranchSlab>().swap(hidden);
            probeTiles.clear();
            jobCount=tileCount;
            trial.elapsed=ms(start,clock::now());
        }
        if(!motionPath.empty()) {
            motion::render(scene,argv[2],motionPath,motionPolicy,customMs,draw,stats,pixels,motionCache,workers,spp,seed,motionReseed);
            return 0;
        }
        auto verify=[&](const auto& reference) {
            for(size_t i=0;i<pixels.size();i++) {
                auto d=pixels[i]-reference[i];
                if(d.x!=0 || d.y!=0 || d.z!=0) throw std::runtime_error("resident mismatch");
            }
        };
#ifdef RT_REPLAY
        draw();
        const auto reference=pixels;
        for(int trial=0;trial<10;trial++) {
            for(int k=0;k<4;k++) {
                pass=Pass(1+(trial+(trial%2 ? 3*k : k))%4);
                auto start=clock::now();
                draw();
                auto elapsed=ms(start,clock::now());
                if(pass==SkipShape) shapes.finish();
                if(pass==SkipQuery) queries.finish();
                if(pass==SkipTrace) traces.finish();
                verify(reference);
                if(trial) timings<<",["<<int(pass)<<","<<elapsed<<"]";
            }
        }
        pass=Normal;
#else
        if(repeats && rounds) throw std::runtime_error("choose one resident measurement");
        if(repeats) {
            auto coldStart=clock::now();
            draw();
            firstDrawMs=ms(coldStart,clock::now());
            const auto reference=pixels;
            const auto expected=stats;
            TileSchedule baseline(tileCount,tileHeight,tileColumns,scene.height,workers,1,false,false,false);
            const bool compare=taskCompare || bvhCompare;
            const bool useQuads=primaryQuad;
            std::vector<LeafKey> hidden;
            std::vector<LeanLeaf> hiddenLean;
            for(int i=-1;i<repeats;i++) {
                for(int j=0;j<(compare?2:1);++j) {
                    bool control=compare && j==(i<0 ? 0 : i%2);
                    activeSchedule=control && taskCompare ? &baseline : &schedule;
                    if(bvhCompare && control) {
                        if(!leanBVH) primaryQuad=false;
                        if(leanBVH) hiddenLean.swap(scene.leanLeaves);
                        else hidden.swap(scene.leafKeys);
                    }
                    auto start=clock::now();
                    draw();
                    auto elapsed=ms(start,clock::now());
                    if(bvhCompare && control) {
                        primaryQuad=useQuads;
                        if(leanBVH) hiddenLean.swap(scene.leanLeaves);
                        else hidden.swap(scene.leafKeys);
                    }
                    verify(reference);
                    if(bvhCompare && (expected.boxTests!=stats.boxTests ||
                                      expected.primitiveTests!=stats.primitiveTests))
                        throw std::runtime_error("BVH comparison changed intersection counts");
                    if(compare && (expected.primary!=stats.primary || expected.bounce!=stats.bounce ||
                                       expected.shadow!=stats.shadow))
                        throw std::runtime_error("comparison changed ray counts");
                    if(i>=0) (control ? controlTimes : timings)<<","<<elapsed;
                }
            }
            activeSchedule=&schedule;
        }
        if(rounds) {
            if(!scene.avx || scene.compactNodes.empty() || sphereMode!=2 || minLanes!=3 ||
               opt.brute || opt.quantized || nearFirst)
                throw std::runtime_error("resident BVH requires compact AVX2, adaptive, full3");
            // One tree, identical addresses. Swap only lookup tables outside the timer.
            std::vector<int> packets,faces;
            auto selectMode=[&](int method) {
                scene.reciprocal=(method&1)!=0;
                if(scene.cacheFaces!=bool(method&2)) {
                    scene.packetByFirst.swap(packets);
                    scene.faceIndex.swap(faces);
                    scene.cacheFaces=!scene.cacheFaces;
                }
            };
            selectMode(0);
            draw();
            const auto reference=pixels;
            // Balanced Latin square: every ordered adjacent pair once per block.
            const int order[4]={0,1,3,2};
            for(int trial=-1;trial<rounds;trial++) for(int j:order) {
                int method=(j+trial+4)%4;
                selectMode(method);
                auto start=clock::now();
                draw();
                auto elapsed=ms(start,clock::now());
                verify(reference);
                if(trial>=0) timings<<",["<<method<<","<<elapsed<<"]";
            }
            selectMode(3);
        }
        if(tileRounds) {
            scene.tileBvh=false;
            draw();
            const auto reference=pixels;
            for(int trial=-1;trial<tileRounds;trial++) {
                const int order[4]={0,1,1,0};
                for(int j:order) {
                    int method=j^((trial+1)&1);
                    scene.tileBvh=method!=0;
                    auto start=clock::now();
                    draw();
                    auto elapsed=ms(start,clock::now());
                    verify(reference);
                    if(trial>=0) tileTimings<<",["<<method<<","<<elapsed<<"]";
                }
            }
            scene.tileBvh=false;
        }
#endif
        if(!centerRaster && !centerRasterAuto) renderStart=clock::now();
        draw();
        auto t2=clock::now();
        std::filesystem::path out(argv[2]);
        if(out.has_parent_path()) std::filesystem::create_directories(out.parent_path());
        if(!denoiseAovPath.empty()) {
            for(const auto* values:{&denoiseAlbedo,&denoiseNormal}) for(Vec v:*values)
                for(double component:{v.x,v.y,v.z})
                    if(!std::isfinite(component) || std::abs(component)>std::numeric_limits<float>::max())
                        throw std::runtime_error("denoise AOV exceeds finite float32 range");
        }
        const int outputWidth=regionOutputMode=="crop"?regionWidth:scene.width;
        const int outputHeight=regionOutputMode=="crop"?regionHeight:scene.height;
        std::vector<Vec> croppedPixels;
        const std::vector<Vec>* outputPixels=&pixels;
        if(regionOutputMode=="crop") {
            croppedPixels=cropImageRegion(pixels,size_t(scene.width),size_t(scene.height),
                                          size_t(regionX),size_t(regionY),size_t(regionWidth),size_t(regionHeight));
            outputPixels=&croppedPixels;
        }
        for(unsigned k=0;k<transportCount;++k)
            writePfm(transport::layerPath(argv[2],k),outputWidth,outputHeight,transportPixels[k]);
        writePfm(argv[2],outputWidth,outputHeight,*outputPixels);
        if(spectralPair) writePfm(std::string(argv[2])+".second.pfm",scene.width,scene.height,secondPixels);
        for(unsigned j=0;j<spectrum.count;++j)
            writePfm(spectrum.outputPath(argv[2],j),scene.width,scene.height,depthPixels[j]);
        if(!emissionPath.empty()) writeEmissionRaw(emissionPath,emissionPixels);
        if(!denoiseAovPath.empty()) {
            const std::filesystem::path prefix(denoiseAovPath);
            if(prefix.has_parent_path()) std::filesystem::create_directories(prefix.parent_path());
            if(regionOutputMode=="crop") {
                auto albedo=cropImageRegion(denoiseAlbedo,size_t(scene.width),size_t(scene.height),
                    size_t(regionX),size_t(regionY),size_t(regionWidth),size_t(regionHeight));
                auto normal=cropImageRegion(denoiseNormal,size_t(scene.width),size_t(scene.height),
                    size_t(regionX),size_t(regionY),size_t(regionWidth),size_t(regionHeight));
                writePfm(denoiseAovPath+".albedo.pfm",outputWidth,outputHeight,albedo);
                writePfm(denoiseAovPath+".normal.pfm",outputWidth,outputHeight,normal);
            } else {
                writePfm(denoiseAovPath+".albedo.pfm",scene.width,scene.height,denoiseAlbedo);
                writePfm(denoiseAovPath+".normal.pfm",scene.width,scene.height,denoiseNormal);
            }
        }
        std::ofstream json(std::string(argv[2])+".json");
        if(!json) throw std::runtime_error("cannot write stats");
        json<<"{\n  \"width\": "<<outputWidth<<", \"height\": "<<outputHeight;
        if(regionOutputMode=="crop") json<<", \"region_output\": \"crop\", \"canvas_width\": "<<scene.width<<", \"canvas_height\": "<<scene.height;
        if(regionEnabled) json<<", \"region\": {\"x\": "<<regionX<<", \"y\": "<<regionY
                             <<", \"width\": "<<regionWidth<<", \"height\": "<<regionHeight<<"}";
        json
            <<", \"grid_skip\": "<<(!scene.medium.occupied[0].empty()?"true":"false")
            <<", \"view_empty\": "<<viewEmpty<<", \"empty_bricks\": "<<scene.medium.emptyBricks
            <<", \"grid_cells\": "<<stats.gridCells<<", \"grid_jumps\": "<<stats.gridJumps
            <<", \"antithetic_camera\": "<<(paired?"true":"false")
            <<", \"camera_center\": "<<(camera==7?"true":"false")
            <<", \"cpu_primary_raster_requested\": "<<((centerRaster||centerRasterAuto)?"true":"false")
            <<", \"cpu_primary_raster_used\": "<<(useCpuPrimaryRaster?"true":"false")
            <<", \"cpu_primary_roi_limited\": "<<(centerRasterRoi?"true":"false")
            <<", \"cpu_primary_auto_gate\": "<<(centerRasterAuto?"true":"false")
            <<", \"cpu_primary_gate_probes\": "<<cpuPrimaryGateProbes
            <<", \"cpu_primary_gate_hits\": "<<cpuPrimaryGateHits
            <<", \"cpu_primary_gate_projected_candidates\": "<<cpuPrimaryGateProjectedCandidates
            <<", \"cpu_primary_gate_primitive_limit\": "<<cpuPrimaryGatePrimitiveLimit
            <<", \"cpu_primary_gate_scene_primitives\": "<<scene.primitives.size()
            <<", \"cpu_primary_fallback_reason\": \""<<cpuPrimaryFallbackReason<<"\""
            <<", \"cpu_primary_raster_setup_ms\": "<<cpuPrimarySetupMs
            <<", \"cpu_primary_buffer_bytes\": "<<cpuPrimaryBuffer.candidateBytes
            <<", \"cpu_primary_peak_scratch_bytes\": "<<cpuPrimaryBuffer.peakScratchBytes
            <<", \"cpu_primary_bvh_nodes_visited\": "<<cpuPrimaryBuffer.bvhNodesVisited
            <<", \"cpu_primary_primitives_scanned\": "<<cpuPrimaryBuffer.geometryPrimitivesScanned
            <<", \"cpu_primary_primitive_tests\": "<<primaryRasterTests
            <<", \"cpu_primary_bvh_fallbacks\": "<<primaryRasterFallbacks
            <<", \"edge_pilot\": "<<edgePilot<<", \"variable_spp\": "<<(edgePilot || !budget.empty()?"true":"false")<<", \"spp\": "<<spp<<", \"strata_requested\": "<<(camera==2?"true":"false")
             <<", \"camera_sampler\": \"" <<(zSampler?"z-sobol":centerTemporalSequence?(camera==13?"shared-sobol-raster-batch":camera==12?"shared-sobol-batch":camera==11?"shared-sobol-raster":"shared-sobol"):
                          centerRasterAuto?"shared-jitter-raster-auto":camera==8?"shared-jitter":camera==7?"center":cameraName(camera==6?16384:camera==5?8192:camera==4?4096:camera==2?256:
                          camera==3 || paired?512:camera?128:0,spp))<<"\""
             <<", \"camera_jitter\": ";
        if(camera==8 || camera==10 || camera==11) json<<"["<<std::setprecision(17)<<sharedCameraX<<", "<<sharedCameraY<<"]";
        else json<<"null";
        if(centerTemporalSequence)
            json<<", \"camera_sequence_index\": "<<cameraSequenceIndex
                <<", \"camera_sequence_key\": "<<cameraSequenceKey;
        if(centerTemporalSequenceBatch)
            json<<", \"camera_sequence_count\": "<<cameraSequenceCount;
        json<<", \"seed\": "<<seed<<", \"max_depth\": "<<opt.maxDepth<<scene.spectral.jsonFields()<<spectrum.jsonFields()
            <<", \"rr_depth\": "<<opt.rrDepth<<", \"nee\": "<<(opt.nee?"true":"false")
            <<", \"rr_antithetic\": "<<(opt.rrAntithetic?"true":"false")
            <<", \"brute\": "<<(opt.brute?"true":"false")<<", \"eager_shadows\": "<<(opt.eagerShadows?"true":"false")
#ifdef RT_REPLAY
            <<", \"replay_ms\": ["<<timings.str().substr(1)<<"]"
            <<", \"queries\": "<<queries.flags.size()<<", \"shapes\": "<<shapes.flags.size()
            <<", \"trace_samples\": "<<traces.values.size()
#else
#ifdef RT_WITH_EMBREE
            <<", \"embree_mode\": \""<<backend<<"\", \"embree_robust\": "<<robust
            <<", \"embree_emitters\": \""<<emitterMode<<"\""
            <<", \"refine_fallbacks\": "<<stats.refineFallbacks<<", \"sphere_bvh\": "<<sphereBvh<<", \"sphere_pad\": "<<spherePad
            <<", \"embree_build_ms\": "<<embreeMs
            <<", \"shadow_row\": "<<shadowRow<<", \"primary_width\": "<<primaryPacket<<", \"shadow_width\": "<<shadowPacket
            <<", \"shadow_coherent\": "<<shadowCoherent
            <<", \"primary_packets\": "<<stats.cameraPackets<<", \"shadow_packets\": "<<stats.shadowPackets
            <<", \"shadow_packet_fallback_below\": "<<shadowPacketFallback
            <<", \"shadow_scalar_fallback_calls\": "<<stats.shadowScalarFallbackCalls
            <<", \"shadow_scalar_fallback_rays\": "<<stats.shadowScalarFallbackRays
#endif
            <<", \"task_pe\": "<<taskPE<<", \"task_split\": "<<taskSplit
            <<", \"task_pe_auto\": "<<taskAuto<<", \"hybrid_available\": "<<(placement.fastMask!=0)
            <<", \"p_workers\": "<<(taskPE ? placement.fast : 0)<<", \"p_weighted_tiles\": "<<schedule.fastTiles
            <<", \"queue_claims\": "<<schedule.queueClaims<<", \"stolen_tiles\": "<<schedule.stolenTiles
            <<", \"workers\": "<<workers<<", \"task_dynamic\": "<<taskDynamic<<", \"task_assist\": "<<taskAssist
            <<", \"task_history\": "<<taskHistory<<", \"assisted_rows\": "<<schedule.assistedRows
            <<", \"first_draw_ms\": "<<firstDrawMs<<", \"task_chunk\": "<<taskChunk<<", \"tile\": "<<tile<<", \"worker_setup_ms\": "<<workerSetup
            <<", \"bvh_control_ms\": ["<<(bvhCompare ? controlTimes.str().substr(1) : "")<<"]"
            <<", \"task_control_ms\": ["<<(taskCompare ? controlTimes.str().substr(1) : "")<<"]"
            <<", \"resident_ms\": ["<<(repeats ? timings.str().substr(1) : "")<<"]"
            <<", \"resident_bvh_ms\": ["<<(rounds ? timings.str().substr(1) : "")<<"]"
            <<", \"resident_tile_ms\": ["<<(tileRounds ? tileTimings.str().substr(1) : "")<<"]"
#endif
            <<",\n  \"build_ms\": "<<ms(t0,t1)<<", \"scene_load_ms\": "<<sceneLoadMs
            <<", \"cloth_walk_cache_hit\": "<<(scene.clothWalkCacheHit?"true":"false")
             <<", \"cloth_walk_auto\": "<<(scene.autoClothWalk?"true":"false")
             <<", \"cloth_walk_edges\": "<<scene.clothWalkEdges<<", \"cloth_rear_cache_hit\": "<<(scene.clothRearCacheHit?"true":"false")
             <<", \"render_ms\": "<<ms(renderStart,t2)
            <<", \"environment_nee\": "<<(environmentNee?"true":"false")
            <<", \"environment_uniform_share\": "<<std::setprecision(std::numeric_limits<double>::max_digits10)<<environmentUniformShare<<std::setprecision(6)
            <<", \"environment_distribution_ms\": "<<environmentDistributionMs
            <<", \"environment_distribution_bytes\": "<<environmentDistributionBytes
            <<", \"light_shadow_linking\": "<<(scene.hasLinks()?"true":"false")
            <<", \"stochastic_albedo\": "<<(opt.stochasticAlbedo?"true":"false")
            <<", \"stochastic_normal\": "<<(opt.stochasticNormal?"true":"false")
            <<",\n  \"primary_rays\": "<<stats.primary<<", \"bounce_rays\": "<<stats.bounce
            <<", \"visibility_bits\": "<<visibilityBits<<", \"visibility_audit\": "<<auditTile
            <<", \"tile_reuse\": "<<stats.tileReuse<<", \"tile_leak\": "<<stats.tileLeak<<", \"tile_dark\": "<<stats.tileDark
            <<", \"shadow_rays\": "<<stats.shadow<<", \"skipped_shadow_rays\": "<<stats.shadowSkipped
            <<", \"defer_hit\": "<<(opt.hitAttributes==HitAttributes::Path?"true":"false")
            <<", \"deferred_hits\": "<<stats.deferredHits<<", \"resolved_hits\": "<<stats.resolvedHits
            <<", \"resolved_uvs\": "<<stats.resolvedUVs<<", \"mask_children\": "<<(maskChildren?"true":"false")
            <<", \"branch_auto\": "<<(branchAuto?"true":"false")
            <<", \"branch_probe_tiles\": "<<trial.tiles<<", \"branch_probe_ms\": "<<trial.elapsed
            <<", \"branch_build_ms\": "<<trial.build<<", \"branch_probe_wins\": "<<trial.wins
            <<", \"branch_probe_equal\": "<<(trial.equal?"true":"false")<<", \"branch_probe_ratio\": "<<trial.ratio
            <<", \"branch_mask\": "<<(branchMask?"true":"false")
            <<", \"branch_bytes\": "<<scene.branchSlabs.capacity()*sizeof(BranchSlab)
            <<", \"branch_queries\": "<<stats.branchQueries<<", \"branch_rejected\": "<<stats.branchRejected
            <<", \"occupancy_bytes\": "<<scene.leafMasks.size()*sizeof(LeafMask)
            <<", \"occupancy_queries\": "<<stats.maskQueries<<", \"occupancy_rejected\": "<<stats.maskRejected
            <<", \"box_tests\": "<<stats.boxTests<<", \"primitive_tests\": "<<stats.primitiveTests
            <<", \"medium_segments\": "<<stats.mediumSegments<<", \"medium_scatters\": "<<stats.mediumScatters
            <<", \"reciprocal\": "<<reciprocal
            <<", \"face_bytes\": "<<scene.faceIndex.capacity()*sizeof(int)+scene.faceData.capacity()*sizeof(FaceData)
            <<", \"cache_light_geometry\": "<<cacheLightGeometry
            <<", \"light_geometry_bytes\": "<<scene.lightGeometry.capacity()*sizeof(LightGeometry)
            <<", \"cache_camera_frame\": "<<cacheCameraFrame<<", \"camera_frame_ms\": "<<cameraFrameMs
            <<", \"fold\": "<<fold<<", \"sphere_blocks\": "<<scene.sphereBlocks.size()
            <<", \"sphere_bytes\": "<<scene.packetByFirst.size()*sizeof(int)+scene.sphereBlocks.size()*sizeof(Sphere4)
            <<", \"repack_ms\": "<<(packTimes.empty()?0:packTimes[10])
            <<", \"sphere_packets\": "<<stats.spherePackets<<", \"sphere_lanes\": "<<stats.sphereLanes
            <<", \"sphere_candidates\": "<<stats.sphereCandidates
            <<", \"sphere_fallbacks\": "<<stats.sphereFallbacks
            <<", \"sphere_guard_threshold\": "<<sphereGuardThreshold
            <<", \"inline_leaves\": "<<scene.inlineLeaves<<", \"compact8\": "<<compact<<", \"tile_bvh4\": "<<tileBvh<<", \"adaptive\": "<<adaptive<<", \"nearest_only\": "<<nearestOnly
            <<", \"reserved_bytes\": "<<reserved
            <<", \"packed_count\": "<<(scene.packed.size()+scene.gridNodes.size()+scene.compactNodes.size()+scene.tiledNodes.size())<<", \"avx2\": "<<scene.avx<<", \"near_first\": "<<nearFirst
            <<", \"sah\": "<<sah<<", \"wide\": "<<wide<<", \"simd\": "<<scene.simd
            <<", \"node_count\": "<<(scene.nodes.size()+scene.quantizedNodes.size())
            <<", \"leaf_size\": "<<bvhBuild.leafSize<<", \"sah_sweep\": "<<bvhBuild.sweepLimit
            <<", \"sah_stop\": "<<bvhBuild.traversalCost<<", \"cache_build\": "<<(bvhBuild.cacheGeometry?"true":"false")
            <<", \"sah_sparse\": "<<(bvhBuild.sparseBins?"true":"false")
            <<", \"bin_candidates\": "<<scene.bvhStats.binCandidates<<", \"pair_cuts\": "<<scene.bvhStats.pairCuts
            <<", \"stream_pack\": "<<(bvhBuild.streamPack?"true":"false")
            <<", \"pack_plan_bytes\": "<<scene.bvhStats.packPlanBytes<<", \"pack_transitions\": "<<scene.bvhStats.packTransitions
            <<", \"bounds_evaluations\": "<<scene.bvhStats.boundsEvaluations
            <<", \"sweep_nodes\": "<<scene.bvhStats.sweepNodes<<", \"bvh_leaves\": "<<scene.bvhStats.leaves
            <<", \"bvh_max_leaf\": "<<scene.bvhStats.maxLeaf<<", \"build_scratch_bytes\": "<<scene.bvhStats.scratchBytes
            <<", \"guard_faces\": "<<(scene.guardFaces?"true":"false")<<", \"face_inside\": "<<stats.faceInside
            <<", \"face_outside\": "<<stats.faceOutside<<", \"face_divided\": "<<stats.faceDivided
            <<", \"leaf_cache_bytes\": "<<leafCacheBytes<<", \"quad_auto\": "<<autoQuad
            <<", \"quad_saved_groups\": "<<stats.quadSaved<<", \"quad_bypass\": "<<stats.quadBypass
            <<", \"bvh_prefetch\": "<<prefetch8<<", \"compact_node_bytes\": "<<(grid8 ? sizeof(Grid8) : sizeof(Small8))
            <<", \"bvh_history\": "<<history8<<", \"prefetch_issued\": "<<stats.prefetchIssued
            <<", \"prefetch_skipped\": "<<stats.prefetchSkipped
            <<", \"bvh_local\": "<<localBVH<<", \"primary_quads\": "<<stats.primaryQuads
            <<", \"quad_nodes\": "<<stats.quadNodes<<", \"quad_boxes\": "<<stats.quadBoxes
            <<", \"single8\": "<<(single8?"true":"false")<<", \"single_queries\": "<<stats.singleQueries
            <<", \"interval8\": "<<(interval8?"true":"false")<<", \"interval_masks\": "<<stats.intervalMasks
            <<", \"interval_fallback\": "<<stats.intervalFallback
            <<", \"binary_near\": "<<(binaryNear?"true":"false")
            <<", \"sah_longest\": "<<(bvhBuild.longestAxis?"true":"false")<<", \"sah_pack\": "<<bvhBuild.packCost
            <<", \"pack_stack\": "<<scene.bvhStats.packStack<<", \"pack_fallback\": "<<(scene.bvhStats.packFallback?"true":"false")
            <<", \"packed_visits\": "<<stats.packedVisits<<", \"packed_groups\": "<<stats.packedGroups
            <<", \"pruned_entries\": "<<stats.prunedEntries
            <<", \"sah_bins\": "<<(sah?sahBins:0)<<", \"custom_build_ms\": "<<(skipCustom?0:customMs)
            <<", \"bvh_full_bytes\": "<<fullBytes<<", \"bvh_active_bytes\": "<<activeBytes
            <<", \"quantized_bvh\": "<<(opt.quantized?"true":"false")
            <<", \"sobol_packet\": "<<opt.pathSobolPacket<<", \"strata_shadow\": "<<opt.strataShadow<<", \"digit_shift\": "<<opt.digitShift<<", \"prefix_depth\": "<<opt.prefixDepth<<", \"terminal_nee\": "<<opt.terminalNee<<", \"sobol_slots\": "<<(opt.pathSobol ? opt.sobolSlots : 0)
            <<", \"sobol_packets\": "<<stats.sobolPackets<<", \"sobol_used_lanes\": "<<stats.sobolUsedLanes
            <<", \"certified\": "<<stats.certified<<", \"clear_bytes\": "<<scene.segments.prefix.size()*4
            <<", \"cv_partial\": "<<controls.partial<<", \"cv_bvh\": "<<guardBvh<<", \"cv_boxes\": "<<controls.probeStats.boxTests
            <<", \"cv_prims\": "<<controls.probeStats.primitiveTests
            <<", \"cv_probes\": "<<controls.probes<<", \"cv_pixels\": "<<controls.records.size()<<", \"cv_ms\": "<<ms(cvStart,t1)
            <<", \"grid_scale\": "<<gridFactor<<", \"grid_fit\": "<<gridFit<<", \"emitter_grid_bytes\": "<<scene.emitterCdf.size()*sizeof(uint32_t)
            <<", \"light_sampling\": \""<<(opt.lightSampling==LightSampling::Uniform?"uniform":
                                             opt.lightSampling==LightSampling::Power?"power":opt.lightSampling==LightSampling::Tree?"tree":opt.lightSampling==LightSampling::Grid?"grid":"spatial")<<"\""
            <<", \"light_cut\": "<<lightCut<<", \"light_weight_evaluations\": "<<stats.lightWeightEvaluations
            <<", \"direct_bound\": "<<opt.directBound<<", \"direct_budget\": "<<opt.directBudget
            <<", \"bounded_skipped\": "<<stats.boundedSkipped<<", \"budget_skipped\": "<<stats.budgetSkipped
            <<", \"shadow_roulette_tau\": "<<opt.shadowRoulette<<", \"roulette_tests\": "<<stats.rouletteTests
            <<", \"roulette_skipped\": "<<stats.rouletteSkipped
            <<", \"rr_guide_target\": "<<opt.rrGuide
            <<", \"path_roulette_tests\": "<<stats.pathRouletteTests
            <<", \"path_roulette_killed\": "<<stats.pathRouletteKilled
            <<", \"guide_light_evaluations\": "<<stats.guideLightEvaluations
            <<", \"max_pixel_omitted_bound\": ";
        if(opt.shadowRoulette>0) json<<"null";
        else json<<maxPixelBound;
        json<<"\n}\n";
        std::cout<<"render_ms="<<ms(renderStart,t2)<<" primary="<<stats.primary
                 <<" bounce="<<stats.bounce<<" shadow="<<stats.shadow<<" skipped="<<stats.shadowSkipped
                 <<" cpu_primary_raster="<<useCpuPrimaryRaster<<" primitive_tests="<<primaryRasterTests
                 <<" bvh_fallbacks="<<primaryRasterFallbacks<<" setup_ms="<<cpuPrimarySetupMs<<"\n";
    } catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
}
