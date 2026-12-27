#include "rt.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using namespace rt;

struct GBufferPixel {
    int primitive=-1;
    Vec point{},normal{};
    bool ambiguous=false;
    bool edgeAmbiguous=false;
    bool sharedEdgeAmbiguous=false;
};

struct Counts {
    uint64_t primaryRays=0, fallbackRays=0, shadowRays=0;
};

bool supported(const Scene& s) {
    if(s.aperture!=0 || s.medium.enabled || !s.opacityPixels.empty() || !s.normalPixels.empty()) return false;
    for(const Primitive& p:s.primitives) {
        if(p.hasNormals) return false;
        if(p.material<0 || size_t(p.material)>=s.materials.size()) return false;
        const Kind k=s.materials[p.material].kind;
        if(k!=Kind::Diffuse && k!=Kind::Light && k!=Kind::Unlit) return false;
        if(s.materials[p.material].albedoMap>=0) return false;
    }
    return true;
}

using EdgeKey=std::array<uint64_t,6>;
uint64_t doubleBits(double value) {
    if(value==0) value=0; // Treat signed zero as the same geometric coordinate.
    uint64_t bits;
    std::memcpy(&bits,&value,sizeof(bits));
    return bits;
}
EdgeKey edgeKey(Vec a,Vec b) {
    std::array<uint64_t,3> x{doubleBits(a.x),doubleBits(a.y),doubleBits(a.z)};
    std::array<uint64_t,3> y{doubleBits(b.x),doubleBits(b.y),doubleBits(b.z)};
    if(y<x) std::swap(x,y);
    return {x[0],x[1],x[2],y[0],y[1],y[2]};
}

bool preflightProjection(const Scene& s,const CameraFrame& frame) {
    for(const Primitive& p:s.primitives) {
        if(p.hasNormals) return false;
        if(p.shape==Shape::Sphere) {
            const double cz=dot(p.p-frame.eye,frame.forward);
            if(cz+p.radius<=1e-7) continue;
            if(cz-p.radius<=1e-7) return false;
            continue;
        }
        if(p.shape!=Shape::Triangle && p.shape!=Shape::Quad) return false;
        const Vec v[4]={p.p,p.p+p.u,p.p+p.v,p.p+p.u+p.v};
        const int count=p.shape==Shape::Quad?4:3;
        for(int i=0;i<count;i++)
            if(!(dot(v[i]-frame.eye,frame.forward)>1e-7)) return false;
    }
    return true;
}

bool rasterize(const Scene& s,std::vector<GBufferPixel>& g,uint64_t& sphereFallbackPixels,
               uint64_t& edgeAmbiguousPixels,uint64_t& sharedEdgeAmbiguousPixels,bool preflight) {
    const CameraFrame frame=makeCameraFrame(s);
    if(preflight && !preflightProjection(s,frame)) return false;
    g.assign(size_t(s.width)*size_t(s.height),{});
    std::map<EdgeKey,unsigned> edgeUse;
    for(const Primitive& p:s.primitives) {
        if(p.shape==Shape::Sphere) continue;
        const int count=p.shape==Shape::Quad?2:1;
        for(int tri=0;tri<count;tri++) {
            Vec v[3];
            if(p.shape==Shape::Quad && tri==1) {
                v[0]=p.p+p.u; v[1]=p.p+p.u+p.v; v[2]=p.p+p.v;
            } else { v[0]=p.p; v[1]=p.p+p.u; v[2]=p.p+p.v; }
            for(int e=0;e<3;e++) ++edgeUse[edgeKey(v[e],v[(e+1)%3])];
        }
    }
    for(size_t pi=0;pi<s.primitives.size();++pi) {
        const Primitive& p=s.primitives[pi];
        if(p.hasNormals) return false;
        if(p.shape==Shape::Sphere) {
            // The projected bounding cube encloses the sphere. Its pixels are
            // conservative BVH fallback candidates; false positives are safe.
            const Vec c=p.p-frame.eye;
            const double cx=dot(c,frame.right),cy=dot(c,frame.up),cz=dot(c,frame.forward);
            const double r=p.radius;
            if(cz+r<=1e-7) continue;
            // A camera/near-plane crossing needs clipping and is kept on all-ray mode.
            if(cz-r<=1e-7) return false;
            auto bounds=[](double a,double z,double radius,double scale,double offset,double extent) {
                double lo=std::numeric_limits<double>::infinity();
                double hi=-std::numeric_limits<double>::infinity();
                for(double av:{a-radius,a+radius}) for(double zv:{z-radius,z+radius}) {
                    const double screen=(av/(zv*scale)+offset)*extent;
                    lo=std::min(lo,screen); hi=std::max(hi,screen);
                }
                return std::pair<double,double>{lo,hi};
            };
            const auto xb=bounds(cx,cz,r,frame.scale,1.0,.5*frame.width);
            const auto yb=bounds(cy,cz,r,frame.scale*frame.height/frame.width,1.0,.5*frame.height);
            const double sx0=std::max(0.0,xb.first),sx1=std::min(double(s.width),xb.second);
            const double sy0=std::max(0.0,double(s.height)-yb.second),sy1=std::min(double(s.height),double(s.height)-yb.first);
            const int x0=std::max(0,int(std::ceil(sx0-.5))),x1=std::min(s.width-1,int(std::floor(sx1-.5)));
            const int y0=std::max(0,int(std::ceil(sy0-.5))),y1=std::min(s.height-1,int(std::floor(sy1-.5)));
            for(int y=y0;y<=y1;y++) for(int x=x0;x<=x1;x++) {
                GBufferPixel& px=g[size_t(y)*s.width+x];
                if(!px.ambiguous) ++sphereFallbackPixels;
                px.ambiguous=true;
            }
            continue;
        }
        if(p.shape!=Shape::Triangle && p.shape!=Shape::Quad) return false;
        const int triangleCount=p.shape==Shape::Quad?2:1;
        for(int tri=0;tri<triangleCount;tri++) {
        Vec v[3];
        if(p.shape==Shape::Quad && tri==1) {
            v[0]=p.p+p.u; v[1]=p.p+p.u+p.v; v[2]=p.p+p.v;
        } else {
            v[0]=p.p; v[1]=p.p+p.u; v[2]=p.p+p.v;
        }
        const bool sharedEdge[3]={edgeUse[edgeKey(v[1],v[2])]>1,
                                  edgeUse[edgeKey(v[0],v[2])]>1,
                                  edgeUse[edgeKey(v[0],v[1])]>1};
        double sx[3],sy[3],z[3];
        bool clipped=false;
        for(int i=0;i<3;i++) {
            Vec d=v[i]-frame.eye;
            z[i]=dot(d,frame.forward);
            if(!(z[i]>1e-7)) { clipped=true; break; }
            sx[i]=(dot(d,frame.right)/(z[i]*frame.scale)+1)*.5*frame.width;
            sy[i]=(1-dot(d,frame.up)/(z[i]*frame.scale*frame.height/frame.width))*.5*frame.height;
        }
        // Near-plane crossing needs polygon clipping; the caller falls back to all-ray mode.
        if(clipped) return false;
        const double area=(sx[1]-sx[0])*(sy[2]-sy[0])-(sy[1]-sy[0])*(sx[2]-sx[0]);
        if(!std::isfinite(area) || std::abs(area)<1e-12) continue;
        int x0=std::max(0,int(std::ceil(std::min({sx[0],sx[1],sx[2]})-.5)));
        int x1=std::min(s.width-1,int(std::floor(std::max({sx[0],sx[1],sx[2]})-.5)));
        int y0=std::max(0,int(std::ceil(std::min({sy[0],sy[1],sy[2]})-.5)));
        int y1=std::min(s.height-1,int(std::floor(std::max({sy[0],sy[1],sy[2]})-.5)));
        for(int y=y0;y<=y1;y++) for(int x=x0;x<=x1;x++) {
            const double px=x+.5,py=y+.5;
            double b[3];
            b[1]=((px-sx[0])*(sy[2]-sy[0])-(py-sy[0])*(sx[2]-sx[0]))/area;
            b[2]=((sx[1]-sx[0])*(py-sy[0])-(sy[1]-sy[0])*(px-sx[0]))/area;
            b[0]=1-b[1]-b[2];
            const double edgeEps=2e-12;
            if(b[0]<-edgeEps || b[1]<-edgeEps || b[2]<-edgeEps) continue;
            GBufferPixel& dst=g[size_t(y)*s.width+x];
            if(std::min({b[0],b[1],b[2]})<=edgeEps) {
                if(!dst.edgeAmbiguous) ++edgeAmbiguousPixels;
                if(((b[0]<=edgeEps && sharedEdge[0]) || (b[1]<=edgeEps && sharedEdge[1]) ||
                    (b[2]<=edgeEps && sharedEdge[2])) && !dst.sharedEdgeAmbiguous) {
                    ++sharedEdgeAmbiguousPixels;
                    dst.sharedEdgeAmbiguous=true;
                }
                dst.edgeAmbiguous=true; dst.ambiguous=true; continue;
            }
            const double q0=b[0]/z[0],q1=b[1]/z[1],q2=b[2]/z[2],q=q0+q1+q2;
            if(!(q>0)) continue;
            Vec hit=(v[0]*q0+v[1]*q1+v[2]*q2)/q;
            const Vec n=unit(cross(p.u,p.v));
            const double depth=dot(hit-frame.eye,frame.forward);
            if(dst.primitive>=0) {
                const double oldDepth=dot(dst.point-frame.eye,frame.forward);
                if(std::abs(depth-oldDepth)<=1e-9*std::max(1.0,depth)) dst.ambiguous=true;
                else if(depth<oldDepth) { dst.primitive=int(pi); dst.point=hit; dst.normal=n; }
            } else { dst.primitive=int(pi); dst.point=hit; dst.normal=n; }
        }
        }
    }
    return true;
}

Vec shade(const Scene& s,int primitive,Vec point,Vec normal,Counts& counts) {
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
        Ray shadow{point+n*1e-7,wi,1e-7,dist-2e-7};
        Hit obstruction; Stats stats;
        ++counts.shadowRays;
        if(s.intersect(shadow,obstruction,stats,false,true,HitAttributes::Path)) continue;
        const Vec le=s.emissionRadiance(li,-wi);
        result=result+(m.color*le)*(c0*c1*light.area()/(pi*dist*dist));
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

std::vector<Vec> renderHybrid(const Scene& s,Counts& counts,uint64_t& sphereFallbackPixels,
                              uint64_t& edgeAmbiguousPixels,uint64_t& sharedEdgeAmbiguousPixels,
                              bool preflight) {
    std::vector<Vec> image(size_t(s.width)*size_t(s.height));
    std::vector<GBufferPixel> g;
    const bool canRaster=supported(s) && rasterize(s,g,sphereFallbackPixels,edgeAmbiguousPixels,
                                                   sharedEdgeAmbiguousPixels,preflight);
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        const size_t idx=size_t(y)*s.width+x;
        const GBufferPixel* gp=canRaster?&g[idx]:nullptr;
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

void dumpPrimaryReference(const std::string& scenePath,const std::string& outputPath) {
    Scene s; s.load(scenePath); s.build();
    std::vector<GBufferPixel> raster;
    uint64_t spherePixels=0,edgePixels=0,sharedEdgePixels=0;
    const bool rasterSupported=supported(s) && rasterize(s,raster,spherePixels,edgePixels,sharedEdgePixels,true);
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
           <<(rasterSupported && raster[size_t(y)*s.width+x].edgeAmbiguous?1:0)<<'\n';
    }
    if(!out) throw std::runtime_error("failed writing primary reference output");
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
        else if(argc==2) run(argv[1]);
        else throw std::runtime_error("usage: rt_hybrid_primary scene.rt [--dump-reference output.tsv]");
    } catch(const std::exception& e) {
        std::cerr<<"rt_hybrid_primary: "<<e.what()<<"\n";
        return 1;
    }
}
