#include "cpu_primary.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <limits>
#include <utility>

namespace rt {
namespace {
using EdgeKey=std::array<uint64_t,6>;

uint64_t doubleBits(double x) {
    if(x==0) x=0;
    uint64_t bits;
    std::memcpy(&bits,&x,sizeof(bits));
    return bits;
}

EdgeKey edgeKey(Vec a,Vec b) {
    std::array<uint64_t,3> x{doubleBits(a.x),doubleBits(a.y),doubleBits(a.z)};
    std::array<uint64_t,3> y{doubleBits(b.x),doubleBits(b.y),doubleBits(b.z)};
    if(y<x) std::swap(x,y);
    return {x[0],x[1],x[2],y[0],y[1],y[2]};
}

bool supported(const Scene& s,std::string* reason) {
    auto reject=[&](const char* why) { if(reason) *reason=why; return false; };
    if(s.aperture!=0) return reject("depth of field is unsupported");
    if(s.medium.enabled) return reject("participating media are unsupported");
    if(s.hasLinks()) return reject("linked light/shadow transport is unsupported");
    if(!s.opacityPixels.empty()) return reject("opacity textures are unsupported");
    if(!s.normalPixels.empty()) return reject("normal textures are unsupported");
    if(!s.materialAlbedoMaps.empty() || !s.albedoPixels.empty())
        return reject("albedo textures are unsupported");
    for(const Primitive& p:s.primitives) {
        if(p.shape!=Shape::Triangle && p.shape!=Shape::Quad && p.shape!=Shape::Sphere)
            return reject("scene contains unsupported primitive geometry");
        if(p.hasNormals) return reject("smooth vertex normals are unsupported");
        if(p.material<0 || size_t(p.material)>=s.materials.size())
            return reject("primitive material index is invalid");
        const Kind kind=s.materials[p.material].kind;
        if(kind!=Kind::Diffuse && kind!=Kind::Light && kind!=Kind::Unlit)
            return reject("scene contains unsupported material");
    }
    return true;
}

bool preflightProjection(const Scene& s,const CameraFrame& frame,std::string* reason) {
    for(const Primitive& p:s.primitives) {
        if(p.shape==Shape::Sphere) {
            const double cz=dot(p.p-frame.eye,frame.forward);
            if(cz+p.radius<=1e-7) continue;
            if(cz-p.radius<=1e-7) {
                if(reason) *reason="sphere crosses camera near plane";
                return false;
            }
            continue;
        }
        const Vec v[4]={p.p,p.p+p.u,p.p+p.v,p.p+p.u+p.v};
        const int count=p.shape==Shape::Quad?4:3;
        for(int i=0;i<count;i++) if(!(dot(v[i]-frame.eye,frame.forward)>1e-7)) {
            if(reason) *reason="polygon crosses camera near plane";
            return false;
        }
    }
    return true;
}
} // namespace

bool buildCpuPrimaryBuffer(const Scene& s,CpuPrimaryBuffer& out,bool preflight,std::string* reason) {
    out={};
    if(reason) reason->clear();
    if(!supported(s,reason)) return false;
    const CameraFrame frame=makeCameraFrame(s);
    if(preflight && !preflightProjection(s,frame,reason)) return false;
    out.width=s.width; out.height=s.height;
    out.pixels.assign(size_t(s.width)*size_t(s.height),{});
    out.candidateBytes=out.pixels.capacity()*sizeof(CpuPrimaryPixel);

    size_t edgeCount=0;
    for(const Primitive& p:s.primitives)
        if(p.shape==Shape::Triangle) edgeCount+=3;
        else if(p.shape==Shape::Quad) edgeCount+=6;
    std::vector<EdgeKey> edgeUse;
    edgeUse.reserve(edgeCount);
    for(const Primitive& p:s.primitives) {
        if(p.shape==Shape::Sphere) continue;
        const int triangles=p.shape==Shape::Quad?2:1;
        for(int tri=0;tri<triangles;tri++) {
            Vec v[3];
            if(p.shape==Shape::Quad && tri==1) {
                v[0]=p.p+p.u; v[1]=p.p+p.u+p.v; v[2]=p.p+p.v;
            } else { v[0]=p.p; v[1]=p.p+p.u; v[2]=p.p+p.v; }
            for(int e=0;e<3;e++) edgeUse.push_back(edgeKey(v[e],v[(e+1)%3]));
        }
    }
    std::sort(edgeUse.begin(),edgeUse.end());
    out.peakScratchBytes=edgeUse.capacity()*sizeof(EdgeKey);
    auto isSharedEdge=[&](const EdgeKey& key) {
        const auto range=std::equal_range(edgeUse.begin(),edgeUse.end(),key);
        return range.second-range.first>1;
    };

    for(size_t primitiveIndex=0;primitiveIndex<s.primitives.size();primitiveIndex++) {
        const Primitive& p=s.primitives[primitiveIndex];
        if(p.shape==Shape::Sphere) {
            // Project all corners of a view-space cube around the sphere. The
            // rectangle can over-cover, but cannot omit a sphere hit.
            const Vec c=p.p-frame.eye;
            const double cx=dot(c,frame.right),cy=dot(c,frame.up),cz=dot(c,frame.forward),r=p.radius;
            if(cz+r<=1e-7) continue;
            if(cz-r<=1e-7) {
                if(reason) *reason="sphere crosses camera near plane";
                out={}; return false;
            }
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
            const double sy0=std::max(0.0,double(s.height)-yb.second);
            const double sy1=std::min(double(s.height),double(s.height)-yb.first);
            const int x0=std::max(0,int(std::ceil(sx0-.5)));
            const int x1=std::min(s.width-1,int(std::floor(sx1-.5)));
            const int y0=std::max(0,int(std::ceil(sy0-.5)));
            const int y1=std::min(s.height-1,int(std::floor(sy1-.5)));
            for(int y=y0;y<=y1;y++) for(int x=x0;x<=x1;x++) {
                CpuPrimaryPixel& px=out.pixels[size_t(y)*s.width+x];
                if(!px.ambiguous) ++out.sphereFallbackPixels;
                px.ambiguous=true;
            }
            continue;
        }

        const int triangles=p.shape==Shape::Quad?2:1;
        for(int tri=0;tri<triangles;tri++) {
            Vec v[3];
            if(p.shape==Shape::Quad && tri==1) {
                v[0]=p.p+p.u; v[1]=p.p+p.u+p.v; v[2]=p.p+p.v;
            } else { v[0]=p.p; v[1]=p.p+p.u; v[2]=p.p+p.v; }
            const bool sharedEdge[3]={isSharedEdge(edgeKey(v[1],v[2])),
                                      isSharedEdge(edgeKey(v[0],v[2])),
                                      isSharedEdge(edgeKey(v[0],v[1]))};
            double sx[3],sy[3],z[3];
            for(int i=0;i<3;i++) {
                const Vec d=v[i]-frame.eye;
                z[i]=dot(d,frame.forward);
                if(!(z[i]>1e-7)) { if(reason) *reason="polygon crosses camera near plane"; out={}; return false; }
                sx[i]=(dot(d,frame.right)/(z[i]*frame.scale)+1)*.5*frame.width;
                sy[i]=(1-dot(d,frame.up)/(z[i]*frame.scale*frame.height/frame.width))*.5*frame.height;
            }
            const double area=(sx[1]-sx[0])*(sy[2]-sy[0])-(sy[1]-sy[0])*(sx[2]-sx[0]);
            if(!std::isfinite(area) || std::abs(area)<1e-12) continue;
            const int x0=std::max(0,int(std::ceil(std::min({sx[0],sx[1],sx[2]})-.5)));
            const int x1=std::min(s.width-1,int(std::floor(std::max({sx[0],sx[1],sx[2]})-.5)));
            const int y0=std::max(0,int(std::ceil(std::min({sy[0],sy[1],sy[2]})-.5)));
            const int y1=std::min(s.height-1,int(std::floor(std::max({sy[0],sy[1],sy[2]})-.5)));
            for(int y=y0;y<=y1;y++) for(int x=x0;x<=x1;x++) {
                const double px=x+.5,py=y+.5;
                double b[3];
                b[1]=((px-sx[0])*(sy[2]-sy[0])-(py-sy[0])*(sx[2]-sx[0]))/area;
                b[2]=((sx[1]-sx[0])*(py-sy[0])-(sy[1]-sy[0])*(px-sx[0]))/area;
                b[0]=1-b[1]-b[2];
                constexpr double edgeEps=2e-12;
                if(b[0]<-edgeEps || b[1]<-edgeEps || b[2]<-edgeEps) continue;
                CpuPrimaryPixel& dst=out.pixels[size_t(y)*s.width+x];
                if(std::min({b[0],b[1],b[2]})<=edgeEps) {
                    if(!dst.edgeAmbiguous) ++out.edgeAmbiguousPixels;
                    if(((b[0]<=edgeEps && sharedEdge[0]) || (b[1]<=edgeEps && sharedEdge[1]) ||
                        (b[2]<=edgeEps && sharedEdge[2])) && !dst.sharedEdgeAmbiguous) {
                        ++out.sharedEdgeAmbiguousPixels;
                        dst.sharedEdgeAmbiguous=true;
                    }
                    dst.edgeAmbiguous=true; dst.ambiguous=true; continue;
                }
                const double q0=b[0]/z[0],q1=b[1]/z[1],q2=b[2]/z[2],q=q0+q1+q2;
                if(!(q>0)) continue;
                const Vec hit=(v[0]*q0+v[1]*q1+v[2]*q2)/q;
                const Vec n=unit(cross(p.u,p.v));
                const double depth=dot(hit-frame.eye,frame.forward);
                if(dst.primitive>=0) {
                    const double oldDepth=dot(dst.point-frame.eye,frame.forward);
                    if(std::abs(depth-oldDepth)<=1e-9*std::max(1.0,depth)) dst.ambiguous=true;
                    else if(depth<oldDepth) { dst.primitive=int(primitiveIndex); dst.point=hit; dst.normal=n; }
                } else { dst.primitive=int(primitiveIndex); dst.point=hit; dst.normal=n; }
            }
        }
    }
    return true;
}

bool intersectCpuPrimaryCandidate(const Scene& s,const Ray& ray,int primitive,Hit& hit) {
    if(primitive<0 || size_t(primitive)>=s.primitives.size()) return false;
    const Primitive& p=s.primitives[size_t(primitive)];
    if(p.shape!=Shape::Triangle && p.shape!=Shape::Quad) return false;
    double t=std::numeric_limits<double>::infinity();
    Vec normal;
    if(!p.intersect(ray,t,normal)) return false;
    hit.t=t; hit.p=ray.o+ray.d*t; hit.n=p.shadingNormalAt(hit.p,normal);
    hit.primitive=primitive; hit.uv=p.texcoordAt(hit.p,normal);
    return true;
}

} // namespace rt
