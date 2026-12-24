#include "rt.hpp"

#include <chrono>
#include <cmath>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

using namespace rt;

struct Candidate {
    int light=-1;
    Vec point{}, integrand{};
    double target=0, proposal=0, lightPdf=0, bsdfPdf=0, weight=0;
};
struct Reservoir {
    Candidate selected{};
    double weightSum=0;
    unsigned count=0;
};
struct ReuseWork {
    uint64_t neighborEvaluations=0, supportEvaluations=0, reusedPixels=0;
    uint64_t currentSupportPositive=0, neighborSupportPositive=0;
};

static double luminance(Vec v) { return .2126*v.x+.7152*v.y+.0722*v.z; }
static Vec add(Vec a,Vec b) { return {a.x+b.x,a.y+b.y,a.z+b.z}; }
static Vec mul(Vec a,double b) { return a*b; }
static Vec divv(Vec a,double b) { return a/b; }
static Vec sub(Vec a,Vec b) { return a-b; }
static double square(Vec a) { return dot(a,a); }

static Candidate sampleCandidate(const Scene& scene,Vec p,Vec n,Vec reflectance,
                                 Rng& rng,std::vector<double>& scratch,Stats& stats,bool withMis,
                                 double targetFloor=0) {
    double selectPdf=0;
    const int id=scene.sampleLight(p,LightSampling::Uniform,rng.uniform(),selectPdf,scratch,stats,n);
    if(id<0 || !(selectPdf>0)) return {};
    const Primitive& light=scene.primitives[size_t(id)];
    if(light.shape!=Shape::Quad) throw std::runtime_error("probe currently supports quad emitters only");
    const Vec point=light.p+light.u*rng.uniform()+light.v*rng.uniform();
    const Vec delta=point-p;
    const double dist2=square(delta);
    if(!(dist2>0)) return {};
    const Vec wi=delta/std::sqrt(dist2);
    const double cosReceiver=std::max(0.0,dot(n,wi));
    const Vec lightNormal=unit(cross(light.u,light.v));
    const double cosLight=std::max(0.0,dot(lightNormal,-wi));
    const double area=light.area();
    const double proposal=selectPdf/area;
    if(!(cosReceiver>0 && cosLight>0 && proposal>0))
        return {id,point,{},targetFloor,proposal,0,0,proposal>0 ? targetFloor/proposal : 0};
    const Vec emitted=scene.materials[size_t(light.material)].color;
    Vec integrand=reflectance*emitted*(cosReceiver*cosLight/(pi*dist2));
    const double lightPdf=proposal*dist2/cosLight;
    const double bsdfPdf=cosReceiver/pi;
    if(withMis) {
        const double light2=lightPdf*lightPdf,bsdf2=bsdfPdf*bsdfPdf;
        integrand=integrand*(light2/(light2+bsdf2));
    }
    const double target=std::max(luminance(integrand),targetFloor);
    return {id,point,integrand,target,proposal,lightPdf,bsdfPdf,target/proposal};
}

static Candidate evaluateCandidate(const Scene& scene,Vec p,Vec n,Vec reflectance,
                                   int id,Vec point,bool withMis,double targetFloor=0) {
    Candidate c;
    if(id<0) return c;
    const Primitive& light=scene.primitives[size_t(id)];
    const Vec delta=point-p;
    const double dist2=square(delta);
    if(!(dist2>0)) return c;
    const Vec wi=delta/std::sqrt(dist2);
    const double cosReceiver=std::max(0.0,dot(n,wi));
    const Vec lightNormal=unit(cross(light.u,light.v));
    const double cosLight=std::max(0.0,dot(lightNormal,-wi));
    const double proposal=1.0/(double(scene.lights.size())*light.area());
    Vec integrand{};
    double lightPdf=0,bsdfPdf=0;
    if(cosReceiver>0 && cosLight>0 && proposal>0) {
        const Vec emitted=scene.materials[size_t(light.material)].color;
        integrand=reflectance*emitted*(cosReceiver*cosLight/(pi*dist2));
        lightPdf=proposal*dist2/cosLight;
        bsdfPdf=cosReceiver/pi;
        if(withMis) {
            const double light2=lightPdf*lightPdf,bsdf2=bsdfPdf*bsdfPdf;
            integrand=integrand*(light2/(light2+bsdf2));
        }
    }
    const double target=std::max(luminance(integrand),targetFloor);
    return {id,point,integrand,target,proposal,lightPdf,bsdfPdf,target/proposal};
}

static Reservoir makeReservoir(const Scene& scene,Vec p,Vec n,Vec reflectance,
                               unsigned count,Rng& rng,std::vector<double>& scratch,
                               Stats& stats,bool withMis,double targetFloor=0) {
    Reservoir r;
    for(unsigned i=0;i<count;++i) {
        Candidate c=sampleCandidate(scene,p,n,reflectance,rng,scratch,stats,withMis,targetFloor);
        r.weightSum+=c.weight;
        ++r.count;
        if(c.weight>0 && rng.uniform()*r.weightSum<c.weight) r.selected=c;
    }
    return r;
}

static bool visible(const Scene& scene,Vec p,Vec n,const Candidate& c,Stats& stats);

static Vec estimateReservoir(const Scene& scene,Vec p,Vec n,const Reservoir& r,
                             Stats& stats) {
    if(!(r.weightSum>0) || !r.count || !(r.selected.target>0) ||
       !(square(r.selected.integrand)>0)) return {};
    if(!visible(scene,p,n,r.selected,stats)) return {};
    return mul(divv(r.selected.integrand,r.selected.target),r.weightSum/double(r.count));
}

static Vec spatialReuse(const Scene& scene,Vec p,Vec n,Vec reflectance,
                        const Reservoir& local,const Reservoir& neighbor,
                        Vec neighborP,Vec neighborN,Vec neighborReflectance,
                        Rng& rng,Stats& stats,ReuseWork& work,bool withMis,double targetFloor) {
    Candidate reused;
    double incomingWeight=0;
    if(neighbor.weightSum>0 && neighbor.selected.target>0) {
        ++work.neighborEvaluations;
        reused=evaluateCandidate(scene,p,n,reflectance,neighbor.selected.light,
                                 neighbor.selected.point,withMis,targetFloor);
        if(reused.target>0) ++work.currentSupportPositive;
        incomingWeight=reused.target*neighbor.weightSum/neighbor.selected.target;
    }
    const double weightSum=local.weightSum+incomingWeight;
    if(!(weightSum>0)) return {};
    Candidate selected=(rng.uniform()*weightSum<incomingWeight) ? reused : local.selected;
    if(!(selected.target>0)) return {};
    // Algorithm 6: count only source domains that can produce the selected sample.
    unsigned normalization=local.count;
    ++work.supportEvaluations;
    const Candidate atNeighbor=evaluateCandidate(scene,neighborP,neighborN,neighborReflectance,
        selected.light,selected.point,withMis,targetFloor);
    if(atNeighbor.target>0) {
        normalization+=neighbor.count;
        ++work.neighborSupportPositive;
    }
    Reservoir merged{selected,weightSum,normalization};
    return estimateReservoir(scene,p,n,merged,stats);
}

static bool visible(const Scene& scene,Vec p,Vec n,const Candidate& c,Stats& stats) {
    if(c.light<0 || !(c.target>0)) return false;
    const Vec delta=c.point-p;
    const double distance=length(delta);
    if(!(distance>2e-5)) return false;
    const Vec wi=delta/distance;
    const Vec origin=p+n*1e-6;
    const Vec segment=c.point-origin;
    const double segmentLength=length(segment);
    Ray ray{origin,segment/segmentLength,1e-6,segmentLength-2e-5};
    Hit hit;
    ++stats.shadow;
    return !scene.intersect(ray,hit,stats,false,true);
}

static Vec nee(const Scene& scene,Vec p,Vec n,Vec reflectance,Rng& rng,
               std::vector<double>& scratch,Stats& stats,bool withMis) {
    Candidate c=sampleCandidate(scene,p,n,reflectance,rng,scratch,stats,withMis);
    if(!(c.target>0) || !visible(scene,p,n,c,stats)) return {};
    return divv(c.integrand,c.proposal);
}

static Vec ris(const Scene& scene,Vec p,Vec n,Vec reflectance,unsigned candidates,
               Rng& rng,std::vector<double>& scratch,Stats& stats,bool withMis) {
    Candidate selected;
    double weightSum=0;
    for(unsigned i=0;i<candidates;++i) {
        Candidate c=sampleCandidate(scene,p,n,reflectance,rng,scratch,stats,withMis);
        weightSum+=c.weight;
        if(c.weight>0 && rng.uniform()*weightSum<c.weight) selected=c;
    }
    if(!(weightSum>0) || !(selected.target>0) || !visible(scene,p,n,selected,stats)) return {};
    return mul(divv(selected.integrand,selected.target),weightSum/double(candidates));
}

static Vec bsdfDirect(const Scene& scene,Vec p,Vec n,Vec reflectance,Rng& rng,
                      Stats& stats,bool withMis) {
    if(!withMis) return {};
    const double u=rng.uniform(),v=rng.uniform();
    const double radius=std::sqrt(u),phi=2*pi*v,cosTheta=std::sqrt(1-u);
    const Vec helper=std::abs(n.z)<.999 ? Vec{0,0,1} : Vec{0,1,0};
    const Vec tangent=unit(cross(helper,n)),bitangent=cross(n,tangent);
    const Vec wi=unit(tangent*(radius*std::cos(phi))+bitangent*(radius*std::sin(phi))+n*cosTheta);
    Ray ray{p+n*1e-6,wi};
    Hit hit;
    ++stats.bounce;
    if(!scene.intersect(ray,hit,stats) || hit.primitive<0) return {};
    const Primitive& emitter=scene.primitives[size_t(hit.primitive)];
    const Material& light=scene.materials[size_t(emitter.material)];
    if(light.kind!=Kind::Light || dot(hit.n,-wi)<=0) return {};
    const double cosReceiver=std::max(0.0,dot(n,wi));
    const double bsdfPdf=cosReceiver/pi;
    if(!(bsdfPdf>0)) return {};
    const double lightPdf=scene.lightPdf(hit.primitive,p,hit.p,hit.n,
                                         LightSampling::Uniform,&stats,n);
    const double b2=bsdfPdf*bsdfPdf,l2=lightPdf*lightPdf;
    const double weight=b2/(b2+l2);
    return reflectance*light.color*(cosReceiver/(pi*bsdfPdf)*weight);
}

static Vec quadrature(const Scene& scene,Vec p,Vec n,Vec reflectance,unsigned side,Stats& stats) {
    Vec sum{};
    for(int id:scene.lights) {
        const Primitive& light=scene.primitives[size_t(id)];
        if(light.shape!=Shape::Quad) throw std::runtime_error("probe currently supports quad emitters only");
        const double area=light.area();
        for(unsigned y=0;y<side;++y) for(unsigned x=0;x<side;++x) {
            Candidate c;
            c.light=id;
            c.point=light.p+light.u*((x+.5)/side)+light.v*((y+.5)/side);
            const Vec delta=c.point-p;
            const double dist2=square(delta);
            if(!(dist2>0)) continue;
            const Vec wi=delta/std::sqrt(dist2);
            const double cs=std::max(0.0,dot(n,wi));
            const double cl=std::max(0.0,dot(unit(cross(light.u,light.v)),-wi));
            if(!(cs>0 && cl>0)) continue;
            c.integrand=reflectance*scene.materials[size_t(light.material)].color*(cs*cl/(pi*dist2));
            c.target=luminance(c.integrand);
            if(visible(scene,p,n,c,stats)) sum=add(sum,mul(c.integrand,area/(double(side)*side)));
        }
    }
    return sum;
}

static double relativeRmse(const std::vector<Vec>& mean,const std::vector<Vec>& ref) {
    double error=0,energy=0;
    for(size_t i=0;i<mean.size();++i) {
        error+=square(sub(mean[i],ref[i]));
        energy+=square(ref[i]);
    }
    return energy>0 ? std::sqrt(error/energy) : 0;
}

static double meanLuminance(const std::vector<Vec>& values) {
    double sum=0;
    for(Vec v:values) sum+=luminance(v);
    return values.empty() ? 0 : sum/double(values.size());
}

static double meanVariance(const std::vector<std::vector<Vec>>& samples) {
    double total=0;
    size_t values=0;
    for(const auto& pixel:samples) {
        Vec mean{};
        for(Vec v:pixel) mean=add(mean,v);
        mean=divv(mean,double(pixel.size()));
        for(Vec v:pixel) total+=square(sub(v,mean));
        values+=pixel.size()*3;
    }
    return values>0 ? total/double(values) : 0;
}

struct HistoryPoint {
    Vec p,n,reflectance;
    int primitive=-1;
};
struct TemporalResult {
    std::vector<Vec> localMean, temporalMean;
    double localVariance=0, temporalVariance=0;
    uint64_t accepted=0, rejected=0, previousCandidates=0, shadowRays=0, reprojectionRays=0;
    ReuseWork work;
};

static TemporalResult temporalProbe(const Scene& scene,const CameraFrame& camera,
    const std::vector<Vec>& points,const std::vector<Vec>& normals,
    const std::vector<Vec>& reflectances,const std::vector<int>& primitives,
    const std::vector<std::vector<Reservoir>>& local,unsigned seeds,unsigned candidates,bool withMis,
    double cameraShift,bool movingOccluder) {
    constexpr unsigned side=8;
    CameraFrame previous=camera;
    // Translate the previous camera without changing its orientation.
    previous.eye=previous.eye+camera.right*cameraShift;
    std::unique_ptr<Scene> changed;
    if(movingOccluder) {
        changed=std::make_unique<Scene>(scene);
        bool moved=false;
        for(auto& p:changed->primitives) {
            if(p.shape==Shape::Sphere && changed->materials[size_t(p.material)].kind==Kind::Diffuse) {
                p.p=p.p+camera.right*0.7;
                moved=true;
                break;
            }
        }
        if(!moved) throw std::runtime_error("moving occluder requires a diffuse sphere");
        changed->build();
    }
    const Scene& oldScene=changed?*changed:scene;
    std::array<HistoryPoint,side*side> history;
    for(unsigned y=0;y<side;++y) for(unsigned x=0;x<side;++x) {
        Ray ray=cameraRay(previous,(x+.5)*camera.width/side,(y+.5)*camera.height/side);
        Hit hit; Stats stats;
        if(!oldScene.intersect(ray,hit,stats)) continue;
        const Material& mat=scene.materials[size_t(scene.primitives[size_t(hit.primitive)].material)];
        if(mat.kind!=Kind::Diffuse) continue;
        history[y*side+x]={hit.p,dot(ray.d,hit.n)<0?hit.n:-hit.n,mat.color,hit.primitive};
    }
    std::vector<int> mapping(points.size(),-1);
    TemporalResult result;
    for(size_t i=0;i<points.size();++i) {
        Vec v=points[i]-previous.eye;
        double z=dot(v,previous.forward);
        if(z>0) {
            double sx=(dot(v,previous.right)/(z*previous.scale)+1)*.5*camera.width;
            double sy=(1-dot(v,previous.up)/(z*previous.scale)*camera.width/camera.height)*.5*camera.height;
            if(sx>=0 && sy>=0 && sx<camera.width && sy<camera.height) {
                unsigned x=unsigned(sx*side/camera.width),y=unsigned(sy*side/camera.height);
                const HistoryPoint& h=history[y*side+x];
                // Check visibility at the exact reprojected location as well
                // as the nearest stored sample to reject disocclusions.
                Hit projected; Stats st;
                ++result.reprojectionRays;
                bool same=oldScene.intersect(cameraRay(previous,sx,sy),projected,st) &&
                    projected.primitive==primitives[i] &&
                    length(projected.p-points[i])<1e-4;
                if(same && h.primitive==primitives[i] && dot(h.n,normals[i])>.9 &&
                   length(h.p-points[i])<0.6) mapping[i]=int(y*side+x);
            }
        }
        if(mapping[i]>=0) ++result.accepted; else ++result.rejected;
    }
    std::array<std::vector<Reservoir>,side*side> previousReservoirs;
    for(size_t i=0;i<history.size();++i) {
        const auto& h=history[i];
        if(h.primitive<0) continue;
        previousReservoirs[i].reserve(seeds);
        for(unsigned s=0;s<seeds;++s) {
            Rng rng(0x6a09e667f3bcc909ULL ^ (uint64_t(i)*0x9e3779b97f4a7c15ULL) ^ uint64_t(s+1));
            Stats st; std::vector<double> scratch;
            previousReservoirs[i].push_back(makeReservoir(oldScene,h.p,h.n,h.reflectance,
                candidates,rng,scratch,st,withMis));
            result.previousCandidates+=candidates;
        }
    }
    std::vector<std::vector<Vec>> a(points.size()),b(points.size());
    for(size_t i=0;i<points.size();++i) for(unsigned s=0;s<seeds;++s) {
        Stats sa,sb;
        Vec current=estimateReservoir(scene,points[i],normals[i],local[i][s],sa);
        Vec combined;
        Rng choose(0xbb67ae8584caa73bULL ^ (uint64_t(i)*0x9e3779b97f4a7c15ULL) ^ uint64_t(s+1));
        if(mapping[i]>=0) {
            size_t j=size_t(mapping[i]); const auto& h=history[j];
            combined=spatialReuse(scene,points[i],normals[i],reflectances[i],local[i][s],
                previousReservoirs[j][s],h.p,h.n,h.reflectance,choose,sb,result.work,withMis,0);
        } else combined=estimateReservoir(scene,points[i],normals[i],local[i][s],sb);
        if(withMis) {
            uint64_t key=0x3c6ef372fe94f82bULL ^ (uint64_t(i)*0x9e3779b97f4a7c15ULL) ^ uint64_t(s+1);
            Rng ba(key),bb(key);
            current=add(current,bsdfDirect(scene,points[i],normals[i],reflectances[i],ba,sa,true));
            combined=add(combined,bsdfDirect(scene,points[i],normals[i],reflectances[i],bb,sb,true));
        }
        a[i].push_back(current); b[i].push_back(combined);
        result.shadowRays+=sb.shadow;
    }
    auto means=[seeds](const std::vector<std::vector<Vec>>& samples) {
        std::vector<Vec> out(samples.size());
        for(size_t i=0;i<samples.size();++i) {
            for(Vec v:samples[i]) out[i]=add(out[i],v);
            out[i]=divv(out[i],double(seeds));
        }
        return out;
    };
    result.localMean=means(a); result.temporalMean=means(b);
    result.localVariance=meanVariance(a); result.temporalVariance=meanVariance(b);
    return result;
}

int main(int argc,char** argv) {
    try {
        if(argc<2 || argc>10) {
            std::cerr<<"usage: rt_restir_di_cpu_probe scene.rt [seeds=128] [grid=128] [ris_candidates=8] [light-only|mis] [spatial_target_floor=0] [--temporal [camera_shift=0.18 [--moving-occluder]]]\n";
            return 2;
        }
        const unsigned seeds=argc>2 ? unsigned(std::stoul(argv[2])) : 128;
        const unsigned grid=argc>3 ? unsigned(std::stoul(argv[3])) : 128;
        const unsigned candidateCount=argc>4 ? unsigned(std::stoul(argv[4])) : 8;
        const std::string mode=argc>5 ? argv[5] : "light-only";
        const double spatialTargetFloor=argc>6 ? std::stod(argv[6]) : 0;
        const bool temporal=argc>7 && std::string(argv[7])=="--temporal";
        const double cameraShift=argc>8 ? std::stod(argv[8]) : 0.18;
        const bool movingOccluder=argc>9 && std::string(argv[9])=="--moving-occluder";
        if(argc>9 && !movingOccluder) throw std::runtime_error("unknown moving occluder option");
        if(!std::isfinite(cameraShift)) throw std::runtime_error("camera shift must be finite");
        if(argc>7 && (!temporal || spatialTargetFloor!=0))
            throw std::runtime_error("--temporal requires zero target floor");
        const bool withMis=mode=="mis";
        if(!seeds || grid<8 || !candidateCount || candidateCount>4096 ||
           !(spatialTargetFloor>=0) || !std::isfinite(spatialTargetFloor))
            throw std::runtime_error("seeds and candidate count must be positive; grid must be >= 8");
        if(mode!="light-only" && mode!="mis") throw std::runtime_error("mode must be light-only or mis");
        Scene scene;
        scene.load(argv[1]);
        scene.build();
        if(scene.medium.enabled || scene.lights.empty())
            throw std::runtime_error("probe requires a surface scene with area lights");
        constexpr unsigned side=8;
        const CameraFrame camera=makeCameraFrame(scene);
        std::vector<Vec> points,normals,reflectances;
        std::vector<int> primitives;
        std::vector<Stats> stats;
        std::vector<int> pixelAtGrid(side*side,-1);
        for(unsigned y=0;y<side;++y) for(unsigned x=0;x<side;++x) {
            const double sx=(x+.5)*scene.width/side;
            const double sy=(y+.5)*scene.height/side;
            Hit hit;
            Stats st;
            if(!scene.intersect(cameraRay(camera,sx,sy),hit,st) ||
               scene.materials[size_t(scene.primitives[size_t(hit.primitive)].material)].kind!=Kind::Diffuse) continue;
            const Material& material=scene.materials[size_t(scene.primitives[size_t(hit.primitive)].material)];
            Vec n=dot(cameraRay(camera,sx,sy).d,hit.n)<0 ? hit.n : -hit.n;
            pixelAtGrid[y*side+x]=static_cast<int>(points.size());
            points.push_back(hit.p); normals.push_back(n); reflectances.push_back(material.color);
            primitives.push_back(hit.primitive);
            stats.push_back({});
        }
        if(points.empty()) throw std::runtime_error("no diffuse receiver points found");
        const size_t pixelCount=points.size();
        std::vector<Vec> reference(pixelCount);
        const auto quadStart=std::chrono::steady_clock::now();
        for(size_t i=0;i<pixelCount;++i)
            reference[i]=quadrature(scene,points[i],normals[i],reflectances[i],grid,stats[i]);
        const double referenceMs=std::chrono::duration<double,std::milli>(
            std::chrono::steady_clock::now()-quadStart).count();

        std::vector<std::vector<Vec>> baseline(pixelCount),risOne(pixelCount),risMany(pixelCount),risSpatial(pixelCount);
        std::vector<std::vector<Reservoir>> spatialReservoirs(pixelCount);
        const auto estimatorStart=std::chrono::steady_clock::now();
        ReuseWork reuseWork;
        uint64_t spatialShadowRays=0;
        uint64_t neeShadowRays=0,risOneShadowRays=0,risManyShadowRays=0;
        uint64_t neeBsdfRays=0,risOneBsdfRays=0,risManyBsdfRays=0,spatialBsdfRays=0;
        for(size_t pixel=0;pixel<pixelCount;++pixel) {
            baseline[pixel].reserve(seeds); risOne[pixel].reserve(seeds); risMany[pixel].reserve(seeds);
            risSpatial[pixel].reserve(seeds); spatialReservoirs[pixel].reserve(seeds);
            for(unsigned sample=0;sample<seeds;++sample) {
                const uint64_t key=0x8f3f73b5cf1c9adeULL ^
                    (uint64_t(pixel)*0x9e3779b97f4a7c15ULL) ^ uint64_t(sample+1);
                Rng a(key),b(key),c(key),ba(key),bb(key),bc(key);
                Stats sa,sb,sc,sba,sbb,sbc;
                std::vector<double> scratchA,scratchB,scratchC;
                Vec base=nee(scene,points[pixel],normals[pixel],reflectances[pixel],a,scratchA,sa,withMis);
                Vec one=ris(scene,points[pixel],normals[pixel],reflectances[pixel],1,b,scratchB,sb,withMis);
                Vec many=ris(scene,points[pixel],normals[pixel],reflectances[pixel],candidateCount,c,scratchC,sc,withMis);
                Rng spatialRng(key^0xd1b54a32d192ed03ULL);
                std::vector<double> spatialScratch;
                Stats spatialInitStats;
                spatialReservoirs[pixel].push_back(makeReservoir(scene,points[pixel],normals[pixel],
                    reflectances[pixel],candidateCount,spatialRng,spatialScratch,spatialInitStats,
                    withMis,spatialTargetFloor));
                base=add(base,bsdfDirect(scene,points[pixel],normals[pixel],reflectances[pixel],ba,sba,withMis));
                one=add(one,bsdfDirect(scene,points[pixel],normals[pixel],reflectances[pixel],bb,sbb,withMis));
                many=add(many,bsdfDirect(scene,points[pixel],normals[pixel],reflectances[pixel],bc,sbc,withMis));
                baseline[pixel].push_back(base); risOne[pixel].push_back(one); risMany[pixel].push_back(many);
                neeShadowRays+=sa.shadow; risOneShadowRays+=sb.shadow; risManyShadowRays+=sc.shadow;
                neeBsdfRays+=sba.bounce; risOneBsdfRays+=sbb.bounce; risManyBsdfRays+=sbc.bounce;
                stats[pixel].shadow+=sa.shadow+sb.shadow+sc.shadow;
            }
        }
        for(size_t pixel=0;pixel<pixelCount;++pixel) {
            unsigned gx=0,gy=0;
            for(unsigned i=0;i<side*side;++i) if(pixelAtGrid[i]==static_cast<int>(pixel)) { gx=i%side; gy=i/side; break; }
            int neighbor=-1;
            if(gx+1<side) neighbor=pixelAtGrid[gy*side+gx+1];
            if(neighbor<0 && gx>0) neighbor=pixelAtGrid[gy*side+gx-1];
            for(unsigned sample=0;sample<seeds;++sample) {
                Stats spatialStats;
                Rng choose(0x94d049bb133111ebULL ^ (uint64_t(pixel)*0x9e3779b97f4a7c15ULL) ^ uint64_t(sample+1));
                Vec value;
                if(neighbor>=0) value=spatialReuse(scene,points[pixel],normals[pixel],reflectances[pixel],
                    spatialReservoirs[pixel][sample],spatialReservoirs[size_t(neighbor)][sample],
                    points[size_t(neighbor)],normals[size_t(neighbor)],reflectances[size_t(neighbor)],
                    choose,spatialStats,reuseWork,withMis,spatialTargetFloor);
                else value=estimateReservoir(scene,points[pixel],normals[pixel],
                    spatialReservoirs[pixel][sample],spatialStats);
                if(withMis) {
                    Rng bsdf(0x369dea0f31a53f85ULL ^ (uint64_t(pixel)*0x9e3779b97f4a7c15ULL) ^ uint64_t(sample+1));
                    value=add(value,bsdfDirect(scene,points[pixel],normals[pixel],reflectances[pixel],
                                              bsdf,spatialStats,true));
                }
                risSpatial[pixel].push_back(value);
                spatialShadowRays+=spatialStats.shadow;
                spatialBsdfRays+=spatialStats.bounce;
                stats[pixel].shadow+=spatialStats.shadow;
            }
        }
        const double estimatorMs=std::chrono::duration<double,std::milli>(
            std::chrono::steady_clock::now()-estimatorStart).count();
        TemporalResult temporalResult;
        if(temporal) temporalResult=temporalProbe(scene,camera,points,normals,reflectances,
            primitives,spatialReservoirs,seeds,candidateCount,withMis,cameraShift,movingOccluder);
        auto means=[](const std::vector<std::vector<Vec>>& values) {
            std::vector<Vec> out(values.size());
            for(size_t i=0;i<values.size();++i) {
                for(Vec v:values[i]) out[i]=add(out[i],v);
                out[i]=divv(out[i],double(values[i].size()));
            }
            return out;
        };
        const auto baselineMean=means(baseline), oneMean=means(risOne), manyMean=means(risMany), spatialMean=means(risSpatial);
        double oneMeanMax=0,oneSampleMax=0;
        for(size_t i=0;i<pixelCount;++i) {
            oneMeanMax=std::max(oneMeanMax,length(sub(baselineMean[i],oneMean[i])));
            for(unsigned sample=0;sample<seeds;++sample)
                oneSampleMax=std::max(oneSampleMax,length(sub(baseline[i][sample],risOne[i][sample])));
        }
        const double baselineVar=meanVariance(baseline), oneVar=meanVariance(risOne), manyVar=meanVariance(risMany), spatialVar=meanVariance(risSpatial);
        std::cout<<std::setprecision(9)
            <<"{\"probe\":\"cpu_restir_di_initial\",\"scene\":\""<<argv[1]<<"\","
            <<"\"mode\":\""<<mode<<"\","
            <<"\"receiver_points\":"<<pixelCount<<",\"seeds\":"<<seeds
            <<",\"reference_grid_per_light\":"<<grid<<",\"ris_candidates\":"<<candidateCount
            <<",\"reference_quadrature_ms\":"<<referenceMs
            <<",\"estimator_trials_cpu_ms\":"<<estimatorMs
            <<",\"candidate_evaluations_nee\":"<<uint64_t(pixelCount)*seeds
            <<",\"candidate_evaluations_ris_one\":"<<uint64_t(pixelCount)*seeds
            <<",\"candidate_evaluations_ris_many\":"<<uint64_t(pixelCount)*seeds*candidateCount
            <<",\"nee_shadow_rays\":"<<neeShadowRays
            <<",\"ris_one_shadow_rays\":"<<risOneShadowRays
            <<",\"ris_many_shadow_rays\":"<<risManyShadowRays
            <<",\"ris_spatial_shadow_rays\":"<<spatialShadowRays
            <<",\"nee_bsdf_rays\":"<<neeBsdfRays
            <<",\"ris_one_bsdf_rays\":"<<risOneBsdfRays
            <<",\"ris_many_bsdf_rays\":"<<risManyBsdfRays
            <<",\"ris_spatial_bsdf_rays\":"<<spatialBsdfRays
            <<",\"nee_relative_rmse\":"<<relativeRmse(baselineMean,reference)
            <<",\"ris_one_relative_rmse\":"<<relativeRmse(oneMean,reference)
            <<",\"ris_many_relative_rmse\":"<<relativeRmse(manyMean,reference)
            <<",\"ris_spatial_relative_rmse\":"<<relativeRmse(spatialMean,reference)
            <<",\"reference_mean_luminance\":"<<meanLuminance(reference)
            <<",\"nee_mean_luminance\":"<<meanLuminance(baselineMean)
            <<",\"ris_many_mean_luminance\":"<<meanLuminance(manyMean)
            <<",\"ris_spatial_mean_luminance\":"<<meanLuminance(spatialMean)
            <<",\"ris_one_mean_max_delta_l2\":"<<oneMeanMax
            <<",\"ris_one_sample_max_delta_l2\":"<<oneSampleMax
            <<",\"nee_mean_variance\":"<<baselineVar
            <<",\"ris_one_mean_variance\":"<<oneVar
            <<",\"ris_many_mean_variance\":"<<manyVar
            <<",\"ris_spatial_mean_variance\":"<<spatialVar
            <<",\"variance_ratio_many_over_nee\":"<<(baselineVar>0 ? manyVar/baselineVar : 0)
            <<",\"variance_ratio_spatial_over_nee\":"<<(baselineVar>0 ? spatialVar/baselineVar : 0)
            <<",\"spatial_initial_candidates_per_output\":"<<candidateCount
            <<",\"spatial_neighbor_evaluations\":"<<reuseWork.neighborEvaluations
            <<",\"spatial_support_evaluations\":"<<reuseWork.supportEvaluations
            <<",\"spatial_current_support_positive\":"<<reuseWork.currentSupportPositive
            <<",\"spatial_neighbor_support_positive\":"<<reuseWork.neighborSupportPositive
            <<",\"spatial_shadow_rays\":"<<spatialShadowRays
            <<",\"spatial_target_floor\":"<<spatialTargetFloor
            <<",\"initial_candidates_per_final_sample\":"<<candidateCount
            <<",\"spatial_reuse\":true,\"temporal_reuse\":"<<(temporal?"true":"false");
        if(temporal) std::cout
            <<",\"previous_camera_shift\":"<<cameraShift
            <<",\"moving_occluder\":"<<(movingOccluder?"true":"false")
            <<",\"temporal_local_relative_rmse\":"<<relativeRmse(temporalResult.localMean,reference)
            <<",\"temporal_relative_rmse\":"<<relativeRmse(temporalResult.temporalMean,reference)
            <<",\"temporal_local_mean_luminance\":"<<meanLuminance(temporalResult.localMean)
            <<",\"temporal_mean_luminance\":"<<meanLuminance(temporalResult.temporalMean)
            <<",\"temporal_local_variance\":"<<temporalResult.localVariance
            <<",\"temporal_variance\":"<<temporalResult.temporalVariance
            <<",\"history_accepted_pixels\":"<<temporalResult.accepted
            <<",\"history_rejected_pixels\":"<<temporalResult.rejected
            <<",\"history_reprojection_rays\":"<<temporalResult.reprojectionRays
            <<",\"history_initial_candidates\":"<<temporalResult.previousCandidates
            <<",\"history_target_evaluations\":"<<temporalResult.work.neighborEvaluations
            <<",\"history_support_evaluations\":"<<temporalResult.work.supportEvaluations
            <<",\"history_current_support_positive\":"<<temporalResult.work.currentSupportPositive
            <<",\"history_neighbor_support_positive\":"<<temporalResult.work.neighborSupportPositive
            <<",\"temporal_shadow_rays\":"<<temporalResult.shadowRays;
        std::cout<<",\"verification_scope\":\"diffuse receivers; one-pass reservoir reuse; fixed area lights; current visibility; deterministic midpoint reference\"}\n";
        return 0;
    } catch(const std::exception& e) {
        std::cerr<<"restir_di_probe: "<<e.what()<<"\n";
        return 1;
    }
}
