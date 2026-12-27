#include "rt.hpp"
#include "cpu_primary.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using namespace rt;

using GBufferPixel=CpuPrimaryPixel;

struct Counts {
    uint64_t primaryRays=0, fallbackRays=0, shadowRays=0;
};

struct ShadowVisibilityRecord { int x,y,lightPrimitive; bool visible; uint32_t blockerPrimitive; double blockerT; int sourcePrimitive; };

Vec shade(const Scene& s,int primitive,Vec point,Vec normal,Counts& counts,
          std::vector<ShadowVisibilityRecord>* visibility=nullptr,int pixelX=-1,int pixelY=-1,
          bool offsetOriginSegment=false,int sourcePrimitive=-1) {
    const Material& m=s.materials[s.primitives[primitive].material];
    if(m.kind==Kind::Unlit) return m.color;
    if(m.kind==Kind::Light) return s.emissionRadiance(primitive,-normal);
    Vec result{};
    const Vec n=normal;
    for(int li:s.lights) {
        const Primitive& light=s.primitives[li];
        const Vec ln=unit(cross(light.u,light.v));
        const Vec lp=light.sampleArea(.5,.5);
        const Vec delta=lp-point;
        const double dist=length(delta);
        if(!(dist>1e-8)) continue;
        const Vec wi=delta/dist;
        const double c0=std::max(0.0,dot(n,wi)),c1=std::max(0.0,dot(ln,-wi));
        if(c0==0 || c1==0) continue;
        const Vec origin=point+n*1e-7;
        const Vec shadowDelta=offsetOriginSegment?lp-origin:delta;
        const double shadowDistance=offsetOriginSegment?length(shadowDelta):dist;
        if(!(shadowDistance>2e-7)) continue;
        const Vec shadowDirection=offsetOriginSegment?shadowDelta/shadowDistance:wi;
        Ray shadow{origin,shadowDirection,1e-7,shadowDistance-2e-7};
        Hit obstruction; Stats stats;
        ++counts.shadowRays;
        const bool blocked=s.intersect(shadow,obstruction,stats,false,true,HitAttributes::Path);
        if(visibility) visibility->push_back({pixelX,pixelY,li,!blocked,
            blocked?uint32_t(obstruction.primitive):std::numeric_limits<uint32_t>::max(),blocked?obstruction.t:0.0,
            sourcePrimitive});
        if(blocked) continue;
        const Vec le=s.emissionRadiance(li,-wi);
        result=result+(m.color*le)*(c0*c1*light.area()/(pi*dist*dist));
    }
    return result;
}

Vec shadeAttributeDirect(const Scene& s,int primitive,Vec point,Vec shadingNormal,Vec viewDirection,
                         Counts& counts,std::vector<ShadowVisibilityRecord>* visibility=nullptr,
                         int pixelX=-1,int pixelY=-1,bool offsetOriginSegment=false) {
    const Primitive& receiver=s.primitives[primitive];
    Material material=s.materials[receiver.material];
    const Vec geometricNormal=receiver.shape==Shape::Sphere ? unit(point-receiver.p) : unit(cross(receiver.u,receiver.v));
    if(dot(shadingNormal,geometricNormal)<0) shadingNormal=-shadingNormal;
    if((material.kind==Kind::Diffuse || material.kind==Kind::Unlit) &&
       (material.albedoMap>=0 || !s.albedoPixels.empty())) {
        const auto uv=receiver.texcoordAt(point,geometricNormal);
        const double u=uv[0]*material.uvScale[0]+material.uvOffset[0];
        const double v=uv[1]*material.uvScale[1]+material.uvOffset[1];
        material.color=material.color*s.sampleAlbedo(material.albedoMap,u,v,0);
    }
    if(material.kind==Kind::Unlit) return material.color;
    if(material.kind==Kind::Light) return s.emissionRadiance(primitive,-viewDirection);
    Vec result{};
    for(int li:s.lights) {
        const Primitive& light=s.primitives[li];
        const Vec ln=unit(cross(light.u,light.v));
        const Vec lp=light.sampleArea(.5,.5);
        const Vec delta=lp-point;
        const double dist=length(delta);
        if(!(dist>1e-8)) continue;
        const Vec wi=delta/dist;
        const double c0=std::max(0.0,dot(shadingNormal,wi));
        const double c1=std::max(0.0,dot(ln,-wi));
        if(c0==0 || c1==0) continue;
        const double sign=dot(geometricNormal,wi)>=0 ? 1.0 : -1.0;
        const Vec origin=point+geometricNormal*(sign*1e-7);
        const Vec shadowDelta=offsetOriginSegment?lp-origin:delta;
        const double shadowDistance=offsetOriginSegment?length(shadowDelta):dist;
        if(!(shadowDistance>2e-7)) continue;
        const Vec shadowDirection=offsetOriginSegment?shadowDelta/shadowDistance:wi;
        Ray shadow{origin,shadowDirection,1e-7,shadowDistance-2e-7};
        Hit obstruction; Stats stats;
        ++counts.shadowRays;
        const bool blocked=s.intersect(shadow,obstruction,stats,false,true,HitAttributes::Path);
        if(visibility) visibility->push_back({pixelX,pixelY,li,!blocked,
            blocked?uint32_t(obstruction.primitive):std::numeric_limits<uint32_t>::max(),blocked?obstruction.t:0.0,
            primitive});
        if(blocked) continue;
        const Vec le=s.emissionRadiance(li,-wi);
        result=result+(material.color*le)*(c0*c1*light.area()/(pi*dist*dist));
    }
    return result;
}

std::vector<Vec> renderFull(const Scene& s,Counts& counts) {
    std::vector<Vec> image(size_t(s.width)*size_t(s.height));
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        Ray ray=cameraRay(s,x+.5,y+.5);
        Hit h; Stats st;
        ++counts.primaryRays;
        if(s.intersect(ray,h,st,false,false,HitAttributes::Full))
            image[size_t(y)*s.width+x]=shade(s,h.primitive,h.p,h.n,counts);
    }
    return image;
}

void dumpDirect(const Scene& s,const std::string& pfmPath,const std::string& maskPath,
                const std::string& shadowSegment) {
    Counts counts;
    std::vector<ShadowVisibilityRecord> visibility;
    std::vector<Vec> image(size_t(s.width)*size_t(s.height));
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        Ray ray=cameraRay(s,x+.5,y+.5);
        Hit h; Stats st;
        ++counts.primaryRays;
        if(s.intersect(ray,h,st,false,false,HitAttributes::Full))
            image[size_t(y)*s.width+x]=shade(s,h.primitive,h.p,h.n,counts,&visibility,x,y,
                                               shadowSegment=="offset-origin",h.primitive);
    }
    {
        std::ofstream out(pfmPath,std::ios::binary);
        if(!out) throw std::runtime_error("cannot write PFM: "+pfmPath);
        out<<"PF\n"<<s.width<<" "<<s.height<<"\n-1.0\n";
        for(int y=s.height-1;y>=0;y--) for(int x=0;x<s.width;x++) {
            const Vec& c=image[size_t(y)*s.width+x];
            const float rgb[3]={float(c.x),float(c.y),float(c.z)};
            out.write(reinterpret_cast<const char*>(rgb),sizeof(rgb));
        }
        if(!out) throw std::runtime_error("failed writing PFM: "+pfmPath);
    }
    {
        std::ofstream out(maskPath);
        if(!out) throw std::runtime_error("cannot write visibility TSV: "+maskPath);
        out<<"RT_SHADOW_VISIBILITY 1\nsize "<<s.width<<" "<<s.height
           <<"\npixel_center 0.5 0.5\nrow_order top_down\n"
           <<"shadow_ray mode="<<shadowSegment<<" origin_offset=1e-7 t_min=1e-7 t_max=segment_distance-2e-7\n"
           <<"sample_area 0.5 0.5\ncolumns x y light_primitive_id visible blocker_primitive_id blocker_t source_primitive_id\n";
        for(const auto& r:visibility)
            out<<r.x<<" "<<r.y<<" "<<r.lightPrimitive<<" "<<(r.visible?1:0)<<" "
               <<r.blockerPrimitive<<" "<<std::setprecision(std::numeric_limits<double>::max_digits10)<<r.blockerT
               <<" "<<r.sourcePrimitive<<"\n";
        if(!out) throw std::runtime_error("failed writing visibility TSV: "+maskPath);
    }
    std::cout<<"direct_reference="<<pfmPath<<" shadow_visibility="<<maskPath
             <<" primary_rays="<<counts.primaryRays<<" shadow_rays="<<counts.shadowRays
             <<" visibility_records="<<visibility.size()<<" shadow_segment="<<shadowSegment<<"\n";
}

void dumpDirectAttributes(const Scene& s,const std::string& pfmPath,const std::string& maskPath,
                          const std::string& shadowSegment) {
    if(s.aperture!=0 || s.medium.enabled || s.hasEnv() || !s.opacityPixels.empty() || !s.normalPixels.empty())
        throw std::runtime_error("attribute direct reference requires a pinhole scene without media, environment, opacity, or normal maps");
    for(const Material& m:s.materials)
        if(m.kind!=Kind::Diffuse && m.kind!=Kind::Light && m.kind!=Kind::Unlit)
            throw std::runtime_error("attribute direct reference supports diffuse, light, and unlit materials only");
    Counts counts;
    std::vector<ShadowVisibilityRecord> visibility;
    std::vector<Vec> image(size_t(s.width)*size_t(s.height));
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        const Ray ray=cameraRay(s,x+.5,y+.5);
        Hit h; Stats st;
        ++counts.primaryRays;
        if(s.intersect(ray,h,st,false,false,HitAttributes::Full))
            image[size_t(y)*s.width+x]=shadeAttributeDirect(s,h.primitive,h.p,h.n,ray.d,counts,
                &visibility,x,y,shadowSegment=="offset-origin");
    }
    {
        std::ofstream out(pfmPath,std::ios::binary);
        if(!out) throw std::runtime_error("cannot write PFM: "+pfmPath);
        out<<"PF\n"<<s.width<<" "<<s.height<<"\n-1.0\n";
        for(int y=s.height-1;y>=0;y--) for(int x=0;x<s.width;x++) {
            const Vec& c=image[size_t(y)*s.width+x];
            const float rgb[3]={float(c.x),float(c.y),float(c.z)};
            out.write(reinterpret_cast<const char*>(rgb),sizeof(rgb));
        }
        if(!out) throw std::runtime_error("failed writing PFM: "+pfmPath);
    }
    {
        std::ofstream out(maskPath);
        if(!out) throw std::runtime_error("cannot write visibility TSV: "+maskPath);
        out<<"RT_SHADOW_VISIBILITY 1\nsize "<<s.width<<" "<<s.height
           <<"\npixel_center 0.5 0.5\nrow_order top_down\n"
           <<"direct_model one_center_area_sample_per_emitter_lambertian_no_mis_no_indirect\n"
           <<"shadow_ray mode="<<shadowSegment<<" origin_offset=geometric_signed_1e-7 t_min=1e-7 t_max=segment_distance-2e-7\n"
           <<"sample_area 0.5 0.5\nlight_samples_per_emitter 1\n"
           <<"albedo_space linear_pfm repeat_bilinear_lod0 uv=material-transformed\n"
           <<"columns x y light_primitive_id visible blocker_primitive_id blocker_t source_primitive_id\n";
        for(const auto& r:visibility)
            out<<r.x<<" "<<r.y<<" "<<r.lightPrimitive<<" "<<(r.visible?1:0)<<" "
               <<r.blockerPrimitive<<" "<<std::setprecision(std::numeric_limits<double>::max_digits10)<<r.blockerT
               <<" "<<r.sourcePrimitive<<"\n";
        if(!out) throw std::runtime_error("failed writing visibility TSV: "+maskPath);
    }
    std::cout<<"attribute_direct_reference="<<pfmPath<<" shadow_visibility="<<maskPath
             <<" primary_rays="<<counts.primaryRays<<" shadow_rays="<<counts.shadowRays
             <<" visibility_records="<<visibility.size()<<" shadow_segment="<<shadowSegment<<"\n";
}

std::vector<Vec> renderHybrid(const Scene& s,Counts& counts,uint64_t& sphereFallbackPixels,
                              uint64_t& edgeAmbiguousPixels,uint64_t& sharedEdgeAmbiguousPixels,
                              bool preflight) {
    std::vector<Vec> image(size_t(s.width)*size_t(s.height));
    CpuPrimaryBuffer primary;
    const bool canRaster=buildCpuPrimaryBuffer(s,primary,preflight);
    if(canRaster) {
        sphereFallbackPixels=primary.sphereFallbackPixels;
        edgeAmbiguousPixels=primary.edgeAmbiguousPixels;
        sharedEdgeAmbiguousPixels=primary.sharedEdgeAmbiguousPixels;
    }
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        const size_t idx=size_t(y)*s.width+x;
        const GBufferPixel* gp=canRaster?&primary.pixels[idx]:nullptr;
        const bool fallback=!gp || gp->ambiguous || gp->primitive<0;
        if(fallback) {
            ++counts.fallbackRays;
            Hit h; Stats st;
            if(s.intersect(cameraRay(s,x+.5,y+.5),h,st,false,false,HitAttributes::Full))
                image[idx]=shade(s,h.primitive,h.p,h.n,counts);
        } else image[idx]=shade(s,gp->primitive,gp->point,gp->normal,counts);
    }
    return image;
}

double checksum(const std::vector<Vec>& image) {
    double sum=0;
    for(const Vec p:image) sum+=p.x+3*p.y+7*p.z;
    return sum;
}

double median(std::vector<double> values) {
    std::sort(values.begin(),values.end());
    const size_t n=values.size();
    return n&1 ? values[n/2] : .5*(values[n/2-1]+values[n/2]);
}

struct GpuCandidate {
    uint32_t primitive=std::numeric_limits<uint32_t>::max();
    bool edge=false;
    bool planeFallback=false;
    Vec position{};
    double distance=0;
};

std::vector<GpuCandidate> readGpuCandidates(const std::string& path,int width,int height) {
    std::ifstream in(path);
    if(!in) throw std::runtime_error("cannot open GPU G-buffer TSV");
    auto expect=[&](const std::string& expected) {
        std::string line;
        if(!std::getline(in,line) || line!=expected)
            throw std::runtime_error("unexpected GPU G-buffer TSV header");
    };
    std::string line;
    int version=0;
    if(!std::getline(in,line)) throw std::runtime_error("missing GPU G-buffer TSV version");
    { std::istringstream row(line); std::string tag;
      if(!(row>>tag>>version) || tag!="RT_GBUFFER_REFERENCE" || (version!=1 && version!=2))
          throw std::runtime_error("unsupported GPU G-buffer TSV version"); }
    if(!std::getline(in,line)) throw std::runtime_error("missing GPU G-buffer size");
    { std::istringstream row(line); std::string key; int w=0,h=0;
      if(!(row>>key>>w>>h) || key!="size" || w!=width || h!=height)
          throw std::runtime_error("GPU G-buffer dimensions do not match scene"); }
    expect("pixel_center 0.5 0.5");
    expect("row_order top_down");
    if(version==2) {
        if(!std::getline(in,line) || line.rfind("position_mode ",0)!=0)
            throw std::runtime_error("missing GPU position mode");
        expect("columns x y primitive_id edge plane_fallback position_x position_y position_z ray_distance");
    } else expect("columns x y primitive_id edge position_x position_y position_z ray_distance");
    std::vector<GpuCandidate> pixels(size_t(width)*height);
    for(int y=0;y<height;y++) for(int x=0;x<width;x++) {
        int inputX=-1,inputY=-1,edge=0,planeFallback=0;
        GpuCandidate& p=pixels[size_t(y)*width+x];
        bool parsed=false;
        if(version==2)
            parsed=bool(in>>inputX>>inputY>>p.primitive>>edge>>planeFallback>>p.position.x>>p.position.y>>p.position.z>>p.distance);
        else parsed=bool(in>>inputX>>inputY>>p.primitive>>edge>>p.position.x>>p.position.y>>p.position.z>>p.distance);
        if(!parsed ||
           inputX!=x || inputY!=y || (edge!=0 && edge!=1) || (planeFallback!=0 && planeFallback!=1))
            throw std::runtime_error("invalid or out-of-order GPU G-buffer TSV row");
        p.edge=edge!=0;
        p.planeFallback=planeFallback!=0;
        if((p.edge || p.planeFallback) && p.primitive!=std::numeric_limits<uint32_t>::max())
            throw std::runtime_error("GPU fallback row must use UINT32_MAX primitive ID");
    }
    return pixels;
}

bool intersectOnePrimitive(const Scene& s,const Ray& ray,uint32_t primitiveId,Hit& h) {
    if(primitiveId>=s.primitives.size()) return false;
    const Primitive& p=s.primitives[primitiveId];
    if(p.shape!=Shape::Triangle && p.shape!=Shape::Quad) return false;
    double t=std::numeric_limits<double>::infinity(); Vec normal;
    if(!p.intersect(ray,t,normal)) return false;
    h.t=t; h.p=ray.o+ray.d*t; h.n=normal; h.primitive=int(primitiveId);
    h.uv=p.texcoordAt(h.p,normal);
    return true;
}

struct CandidateCounts {
    uint64_t fullHits=0,gpuIds=0,edgeFallback=0,planeFallback=0,refinedHits=0,fallbackRays=0;
    uint64_t coverageMismatches=0,idMismatches=0,primitiveMisses=0;
    uint64_t positionErrorsOverTolerance=0,distanceErrorsOverTolerance=0,strictPositionOrDepthErrors=0;
    double gpuPositionError=0,gpuDistanceError=0;
    double refinedPositionError=0,refinedDistanceError=0;
};

std::vector<Hit> renderGpuCandidates(const Scene& s,const std::vector<GpuCandidate>& pixels,CandidateCounts* counts) {
    std::vector<Hit> result(size_t(s.width)*s.height);
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        const size_t i=size_t(y)*s.width+x;
        const GpuCandidate& c=pixels[i];
        const Ray ray=cameraRay(s,x+.5,y+.5);
        if(c.edge || c.planeFallback) {
            if(counts) {
                if(c.edge) ++counts->edgeFallback;
                if(c.planeFallback) ++counts->planeFallback;
                ++counts->fallbackRays;
            }
            Stats stats;
            s.intersect(ray,result[i],stats,false,false,HitAttributes::Full);
            continue;
        }
        if(c.primitive==std::numeric_limits<uint32_t>::max()) continue;
        if(counts) ++counts->gpuIds;
        if(intersectOnePrimitive(s,ray,c.primitive,result[i])) {
            if(counts) ++counts->refinedHits;
            continue;
        }
        if(counts) { ++counts->primitiveMisses; ++counts->fallbackRays; }
        Stats stats;
        s.intersect(ray,result[i],stats,false,false,HitAttributes::Full);
    }
    return result;
}

void verifyGpuCandidates(const std::string& scenePath,const std::string& gpuPath) {
    Scene s; s.load(scenePath); s.build();
    const std::vector<GpuCandidate> gpu=readGpuCandidates(gpuPath,s.width,s.height);
    std::vector<Hit> reference(size_t(s.width)*s.height);
    std::vector<unsigned char> referenceHit(reference.size(),0);
    CandidateCounts counts;
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        const size_t i=size_t(y)*s.width+x;
        Stats stats;
        referenceHit[i]=s.intersect(cameraRay(s,x+.5,y+.5),reference[i],stats,false,false,HitAttributes::Full)?1:0;
        counts.fullHits+=referenceHit[i];
    }
    const std::vector<Hit> refined=renderGpuCandidates(s,gpu,&counts);
    for(size_t i=0;i<gpu.size();i++) {
        const GpuCandidate& c=gpu[i];
        const bool refHit=referenceHit[i]!=0,refinedHit=refined[i].primitive>=0;
        const bool gpuHit=c.primitive!=std::numeric_limits<uint32_t>::max();
        const bool gpuFallback=c.edge || c.planeFallback;
        if(refHit!=refinedHit || (!gpuFallback && refHit!=gpuHit)) ++counts.coverageMismatches;
        if(refHit && !gpuFallback && (!gpuHit || int(c.primitive)!=reference[i].primitive)) ++counts.idMismatches;
        if(!refHit || gpuFallback || !gpuHit || int(c.primitive)!=reference[i].primitive || !refinedHit) continue;
        const Hit& exact=reference[i];
        const double posErr=std::max({std::abs(c.position.x-exact.p.x),std::abs(c.position.y-exact.p.y),
                                      std::abs(c.position.z-exact.p.z)});
        const double distErr=std::abs(c.distance-exact.t);
        counts.gpuPositionError=std::max(counts.gpuPositionError,posErr);
        counts.gpuDistanceError=std::max(counts.gpuDistanceError,distErr);
        counts.positionErrorsOverTolerance+=posErr>3e-5;
        counts.distanceErrorsOverTolerance+=distErr>3e-5;
        if(posErr>3e-5 || distErr>3e-5) ++counts.strictPositionOrDepthErrors;
        const Hit& fixed=refined[i];
        counts.refinedPositionError=std::max(counts.refinedPositionError,
            std::max({std::abs(fixed.p.x-exact.p.x),std::abs(fixed.p.y-exact.p.y),std::abs(fixed.p.z-exact.p.z)}));
        counts.refinedDistanceError=std::max(counts.refinedDistanceError,std::abs(fixed.t-exact.t));
    }
    volatile double sink=0;
    auto checksumHits=[](const std::vector<Hit>& hits) {
        double sum=0;
        for(const Hit& h:hits) if(h.primitive>=0) sum+=h.t+double(h.primitive)*1e-6;
        return sum;
    };
    const std::vector<Hit> warmFull=[&] { std::vector<Hit> hits(reference.size());
        for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) { Stats st;
            s.intersect(cameraRay(s,x+.5,y+.5),hits[size_t(y)*s.width+x],st,false,false,HitAttributes::Full); }
        return hits; }();
    const std::vector<Hit> warmCandidate=renderGpuCandidates(s,gpu,nullptr);
    sink=checksumHits(warmFull)+checksumHits(warmCandidate);
    constexpr size_t repeats=21;
    std::vector<double> fullTimes(repeats),candidateTimes(repeats),ratios(repeats);
    size_t candidateWins=0;
    auto timedFull=[&] {
        const auto begin=std::chrono::steady_clock::now();
        std::vector<Hit> hits(reference.size());
        for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) { Stats st;
            s.intersect(cameraRay(s,x+.5,y+.5),hits[size_t(y)*s.width+x],st,false,false,HitAttributes::Full); }
        const auto end=std::chrono::steady_clock::now(); sink=sink+checksumHits(hits);
        return std::chrono::duration<double,std::milli>(end-begin).count();
    };
    auto timedCandidate=[&] {
        const auto begin=std::chrono::steady_clock::now();
        const auto hits=renderGpuCandidates(s,gpu,nullptr);
        const auto end=std::chrono::steady_clock::now(); sink=sink+checksumHits(hits);
        return std::chrono::duration<double,std::milli>(end-begin).count();
    };
    for(size_t i=0;i<repeats;i++) {
        if(i&1) { candidateTimes[i]=timedCandidate(); fullTimes[i]=timedFull(); }
        else { fullTimes[i]=timedFull(); candidateTimes[i]=timedCandidate(); }
        ratios[i]=candidateTimes[i]/fullTimes[i];
        candidateWins+=candidateTimes[i]<fullTimes[i];
    }
    std::cout<<std::setprecision(12)
        <<"gpu_reference=validated\n"
        <<"all_rt_hits="<<counts.fullHits<<" gpu_valid_ids="<<counts.gpuIds
        <<" single_primitive_hits="<<counts.refinedHits<<" edge_bvh_fallback="<<counts.edgeFallback
        <<" plane_bvh_fallback="<<counts.planeFallback
        <<" primitive_miss_fallback="<<counts.primitiveMisses<<"\n"
        <<"all_rt_coverage_mismatches="<<counts.coverageMismatches<<" all_rt_id_mismatches="<<counts.idMismatches<<"\n"
        <<"gpu_position_max_abs_error="<<counts.gpuPositionError
        <<" gpu_ray_distance_max_error="<<counts.gpuDistanceError
        <<" gpu_position_errors_over_3e-5="<<counts.positionErrorsOverTolerance
        <<" gpu_distance_errors_over_3e-5="<<counts.distanceErrorsOverTolerance
        <<" gpu_either_error_over_3e-5="<<counts.strictPositionOrDepthErrors<<"\n"
        <<"cpu_reintersect_position_max_abs_error="<<counts.refinedPositionError
        <<" cpu_reintersect_ray_distance_max_error="<<counts.refinedDistanceError<<"\n"
        <<"timing_repeats="<<repeats<<" order_swapped=true full_ms_median="<<median(fullTimes)
        <<" candidate_ms_median="<<median(candidateTimes)<<" paired_ratio_median="<<median(ratios)
        <<" candidate_wins="<<candidateWins<<"\n";
    (void)sink;
}

void dumpPrimaryReference(const std::string& scenePath,const std::string& outputPath) {
    Scene s; s.load(scenePath); s.build();
    CpuPrimaryBuffer raster;
    const bool rasterSupported=buildCpuPrimaryBuffer(s,raster,true);
    const uint64_t edgePixels=rasterSupported?raster.edgeAmbiguousPixels:0;
    const uint64_t sharedEdgePixels=rasterSupported?raster.sharedEdgeAmbiguousPixels:0;
    std::ofstream out(outputPath,std::ios::binary);
    if(!out) throw std::runtime_error("cannot open primary reference output");
    out<<"RT_PRIMARY_REFERENCE 1\n"
       <<"size "<<s.width<<' '<<s.height<<"\n"
       <<"pixel_center 0.5 0.5\n"
       <<"depth_convention unit_camera_ray_distance\n"
       <<"miss_id "<<std::numeric_limits<uint32_t>::max()<<"\n"
       <<"raster_supported "<<(rasterSupported?1:0)<<"\n"
       <<"raster_edge_ambiguous_pixels "<<edgePixels<<"\n"
       <<"raster_shared_edge_ambiguous_pixels "<<sharedEdgePixels<<"\n"
       <<"columns x y primitive_id ray_distance raster_edge_ambiguous\n";
    out<<std::setprecision(std::numeric_limits<double>::max_digits10);
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        Hit h; Stats stats;
        const bool hit=s.intersect(cameraRay(s,x+.5,y+.5),h,stats,false,false,HitAttributes::Full);
        out<<x<<' '<<y<<' '<<(hit?uint32_t(h.primitive):std::numeric_limits<uint32_t>::max())
           <<' '<<(hit?h.t:0.0)<<' '
           <<(rasterSupported && raster.pixels[size_t(y)*s.width+x].edgeAmbiguous?1:0)<<'\n';
    }
    if(!out) throw std::runtime_error("failed writing primary reference output");
}

void dumpGbufferReference(const std::string& scenePath,const std::string& outputPath) {
    Scene s; s.load(scenePath); s.build();
    CpuPrimaryBuffer raster;
    const bool rasterSupported=buildCpuPrimaryBuffer(s,raster,true);
    std::ofstream out(outputPath,std::ios::binary);
    if(!out) throw std::runtime_error("cannot open G-buffer reference output");
    out<<std::setprecision(std::numeric_limits<double>::max_digits10);
    out<<"RT_GBUFFER_REFERENCE 3\n"
       <<"size "<<s.width<<' '<<s.height<<"\n"
       <<"pixel_center 0.5 0.5\n"
       <<"row_order top_down\n"
       <<"depth_convention unit_camera_ray_distance\n"
       <<"miss_id "<<std::numeric_limits<uint32_t>::max()<<"\n"
       <<"columns x y primitive_id edge plane_fallback position_x position_y position_z ray_distance material_id geometric_nx geometric_ny geometric_nz shading_nx shading_ny shading_nz uv_u uv_v\n";
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        const size_t i=size_t(y)*s.width+x;
        const bool edge=rasterSupported && raster.pixels[i].edgeAmbiguous;
        Hit h; Stats stats;
        const bool hit=s.intersect(cameraRay(s,x+.5,y+.5),h,stats,false,false,HitAttributes::Full);
        const bool valid=hit && !edge;
        uint32_t primitive=std::numeric_limits<uint32_t>::max();
        uint32_t material=std::numeric_limits<uint32_t>::max();
        Vec position{},geometric{},shading{};
        double distance=0,uvU=0,uvV=0;
        if(valid) {
            primitive=uint32_t(h.primitive);
            const Primitive& p=s.primitives[h.primitive];
            material=uint32_t(p.material);
            position=h.p;
            geometric=p.shape==Shape::Sphere ? unit(h.p-p.p) : unit(cross(p.u,p.v));
            shading=h.n;
            distance=h.t;
            uvU=h.uv[0]; uvV=h.uv[1];
        }
        out<<x<<' '<<y<<' '<<primitive<<' '<<(edge?1:0)<<" 0 "
           <<position.x<<' '<<position.y<<' '<<position.z<<' '<<distance<<' '<<material<<' '
           <<geometric.x<<' '<<geometric.y<<' '<<geometric.z<<' '
           <<shading.x<<' '<<shading.y<<' '<<shading.z<<' '<<uvU<<' '<<uvV<<'\n';
    }
    if(!out) throw std::runtime_error("failed writing G-buffer reference output");
}

void verifyCpuPrimaryRegion(const std::string& scenePath,int x0,int y0,int width,int height) {
    Scene s; s.load(scenePath); s.build();
    const CpuPrimaryRegion region{x0,y0,width,height};
    CpuPrimaryBuffer buffer; std::string reason;
    const bool built=buildCpuPrimaryBuffer(s,buffer,true,&reason,&region,false);
    uint64_t refHits=0,candidateHits=0,clearMisses=0,fallbackPixels=0;
    uint64_t coverageMismatches=0,idMismatches=0;
    double maxDistanceError=0;
    for(int y=y0;y<y0+height;y++) for(int x=x0;x<x0+width;x++) {
        const Ray ray=cameraRay(s,x+.5,y+.5);
        Hit reference; Stats stats;
        const bool referenceHit=s.intersect(ray,reference,stats,false,false,HitAttributes::Full);
        refHits+=referenceHit;
        if(!built) { ++fallbackPixels; continue; }
        const CpuPrimaryPixel& pixel=buffer.pixels[size_t(y-buffer.y0)*buffer.width+size_t(x-buffer.x0)];
        if(pixel.ambiguous) { ++fallbackPixels; continue; }
        Hit candidate;
        const bool candidateHit=pixel.primitive>=0 &&
                                intersectCpuPrimaryCandidate(s,ray,pixel.primitive,candidate);
        if(pixel.primitive<0) ++clearMisses;
        if(candidateHit) ++candidateHits;
        if(candidateHit!=referenceHit) ++coverageMismatches;
        else if(candidateHit) {
            if(candidate.primitive!=reference.primitive) ++idMismatches;
            maxDistanceError=std::max(maxDistanceError,std::abs(candidate.t-reference.t));
        }
    }
    std::cout<<"roi="<<x0<<","<<y0<<","<<width<<","<<height
             <<" supported="<<built<<(built?"":" reason=\""+reason+"\"")
             <<" bvh_nodes_visited="<<buffer.bvhNodesVisited
             <<" primitives_scanned="<<buffer.geometryPrimitivesScanned
             <<" buffer_bytes="<<buffer.candidateBytes<<" scratch_bytes="<<buffer.peakScratchBytes
             <<" reference_hits="<<refHits<<" candidate_hits="<<candidateHits
             <<" clear_misses="<<clearMisses<<" fallback_pixels="<<fallbackPixels
             <<" coverage_mismatches="<<coverageMismatches<<" id_mismatches="<<idMismatches
             <<" max_hit_distance_error="<<maxDistanceError<<"\n";
}

void run(const std::string& path) {
    Scene s; s.load(path); s.build();
    uint64_t sphereFallbackPixels=0;
    Counts fullCounts,hybridCounts;
    const std::vector<Vec> fullImage=renderFull(s,fullCounts);
    uint64_t edgeAmbiguousPixels=0,sharedEdgeAmbiguousPixels=0;
    const std::vector<Vec> hybridImage=renderHybrid(s,hybridCounts,sphereFallbackPixels,edgeAmbiguousPixels,
                                                    sharedEdgeAmbiguousPixels,true);
    Counts legacyCounts; uint64_t legacySphere=0,legacyEdges=0,legacySharedEdges=0;
    const std::vector<Vec> legacyImage=renderHybrid(s,legacyCounts,legacySphere,legacyEdges,legacySharedEdges,false);
    double maxError=0,legacyMaxError=0,sumSq=0;
    for(size_t i=0;i<fullImage.size();i++) {
        const double dx=fullImage[i].x-hybridImage[i].x;
        const double dy=fullImage[i].y-hybridImage[i].y;
        const double dz=fullImage[i].z-hybridImage[i].z;
        maxError=std::max(maxError,std::max({std::abs(dx),std::abs(dy),std::abs(dz)}));
        sumSq+=dx*dx+dy*dy+dz*dz;
        legacyMaxError=std::max(legacyMaxError,std::max({std::abs(fullImage[i].x-legacyImage[i].x),
                                                         std::abs(fullImage[i].y-legacyImage[i].y),
                                                         std::abs(fullImage[i].z-legacyImage[i].z)}));
    }
    const double rmse=std::sqrt(sumSq/(3*std::max<size_t>(1,fullImage.size())));
    const uint64_t hitPixels=uint64_t(s.width)*s.height-hybridCounts.fallbackRays;

    // Alternate path order on every pair to reduce systematic warm-cache/order bias.
    Counts warmFull,warmHybrid,warmLegacy; uint64_t warmSphere=0,warmLegacySphere=0,warmEdges=0,warmLegacyEdges=0;
    uint64_t warmSharedEdges=0,warmLegacySharedEdges=0;
    const auto warmA=renderFull(s,warmFull);
    const auto warmB=renderHybrid(s,warmHybrid,warmSphere,warmEdges,warmSharedEdges,true);
    const auto warmC=renderHybrid(s,warmLegacy,warmLegacySphere,warmLegacyEdges,warmLegacySharedEdges,false);
    volatile double sink=checksum(warmA)+checksum(warmB)+checksum(warmC);
    constexpr size_t repeats=21;
    std::vector<double> fullTimes(repeats),preflightTimes(repeats),legacyTimes(repeats);
    std::vector<double> preflightRatios(repeats),legacyRatios(repeats),variantRatios(repeats);
    size_t preflightWins=0,legacyWins=0;
    auto timed=[&](int variant) {
        Counts c; uint64_t spherePixels=0,edgePixels=0,sharedEdgePixels=0;
        const auto begin=std::chrono::steady_clock::now();
        const auto image=variant==0?renderFull(s,c):renderHybrid(s,c,spherePixels,edgePixels,sharedEdgePixels,variant==1);
        const auto end=std::chrono::steady_clock::now();
        sink=sink+checksum(image);
        return std::chrono::duration<double,std::milli>(end-begin).count();
    };
    for(size_t i=0;i<repeats;i++) {
        if(i&1) { legacyTimes[i]=timed(2); preflightTimes[i]=timed(1); fullTimes[i]=timed(0); }
        else { fullTimes[i]=timed(0); preflightTimes[i]=timed(1); legacyTimes[i]=timed(2); }
        preflightRatios[i]=preflightTimes[i]/fullTimes[i];
        legacyRatios[i]=legacyTimes[i]/fullTimes[i];
        variantRatios[i]=preflightTimes[i]/legacyTimes[i];
        if(preflightTimes[i]<fullTimes[i]) ++preflightWins;
        if(legacyTimes[i]<fullTimes[i]) ++legacyWins;
    }
    const double fullMedian=median(fullTimes),preflightMedian=median(preflightTimes),legacyMedian=median(legacyTimes);
    std::cout<<std::setprecision(12)
        <<"mode="<<(hitPixels?"raster-primary+BVH-shadow":"all-BVH-fallback")<<"\n"
        <<"size="<<s.width<<"x"<<s.height<<"\n"
        <<"full_primary_rays="<<fullCounts.primaryRays<<" hybrid_primary_fallback_rays="<<hybridCounts.fallbackRays<<"\n"
        <<"full_shadow_rays="<<fullCounts.shadowRays<<" hybrid_shadow_rays="<<hybridCounts.shadowRays<<"\n"
        <<"raster_primary_pixels="<<hitPixels<<" fallback_pixels="<<hybridCounts.fallbackRays
        <<" sphere_candidate_pixels="<<sphereFallbackPixels<<" raster_edge_ambiguous_pixels="<<edgeAmbiguousPixels
        <<" raster_shared_edge_ambiguous_pixels="<<sharedEdgeAmbiguousPixels<<"\n"
        <<"rmse="<<rmse<<" max_abs_error="<<maxError<<" legacy_max_abs_error="<<legacyMaxError<<"\n"
        <<"timing_repeats="<<repeats<<" order_swapped=true"
        <<" full_ms_median="<<fullMedian<<" preflight_ms_median="<<preflightMedian
        <<" legacy_hybrid_ms_median="<<legacyMedian
        <<" preflight_full_ratio="<<median(preflightRatios)
        <<" legacy_full_ratio="<<median(legacyRatios)
        <<" preflight_legacy_ratio="<<median(variantRatios)
        <<" preflight_full_wins="<<preflightWins<<" legacy_full_wins="<<legacyWins<<"\n";
    (void)sink;
}
}

int main(int argc,char** argv) {
    try {
        if(argc==4 && std::string(argv[2])=="--dump-reference")
            dumpPrimaryReference(argv[1],argv[3]);
        else if(argc==4 && std::string(argv[2])=="--dump-gbuffer-reference")
            dumpGbufferReference(argv[1],argv[3]);
        else if(argc==4 && std::string(argv[2])=="--verify-gpu")
            verifyGpuCandidates(argv[1],argv[3]);
        else if(argc==7 && std::string(argv[2])=="--verify-cpu-region")
            verifyCpuPrimaryRegion(argv[1],std::stoi(argv[3]),std::stoi(argv[4]),std::stoi(argv[5]),std::stoi(argv[6]));
        else if((argc==5 || argc==7) && std::string(argv[2])=="--dump-direct") {
            std::string shadowSegment="original";
            if(argc==7) {
                if(std::string(argv[5])!="--shadow-segment")
                    throw std::runtime_error("--dump-direct optional argument must be --shadow-segment original|offset-origin");
                shadowSegment=argv[6];
            }
            if(shadowSegment!="original" && shadowSegment!="offset-origin")
                throw std::runtime_error("shadow segment must be original or offset-origin");
            Scene s; s.load(argv[1]); s.build();
            dumpDirect(s,argv[3],argv[4],shadowSegment);
        }
        else if((argc==5 || argc==7) && std::string(argv[2])=="--dump-direct-attributes") {
            std::string shadowSegment="original";
            if(argc==7) {
                if(std::string(argv[5])!="--shadow-segment")
                    throw std::runtime_error("--dump-direct-attributes optional argument must be --shadow-segment original|offset-origin");
                shadowSegment=argv[6];
            }
            if(shadowSegment!="original" && shadowSegment!="offset-origin")
                throw std::runtime_error("shadow segment must be original or offset-origin");
            Scene s; s.load(argv[1]); s.build();
            dumpDirectAttributes(s,argv[3],argv[4],shadowSegment);
        }
        else if(argc==2) run(argv[1]);
        else throw std::runtime_error("usage: rt_hybrid_primary scene.rt [--dump-reference output.tsv | --dump-gbuffer-reference output.tsv | --verify-gpu gpu.tsv | --verify-cpu-region x y width height | --dump-direct linear.pfm visibility.tsv [--shadow-segment original|offset-origin] | --dump-direct-attributes linear.pfm visibility.tsv [--shadow-segment original|offset-origin]]");
    } catch(const std::exception& e) {
        std::cerr<<"rt_hybrid_primary: "<<e.what()<<"\n";
        return 1;
    }
}
