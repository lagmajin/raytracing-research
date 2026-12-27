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

bool supported(const Scene& s,std::string* reason,const std::vector<int>* selected) {
    auto reject=[&](const char* why) { if(reason) *reason=why; return false; };
    if(s.aperture!=0) return reject("depth of field is unsupported");
    if(s.medium.enabled) return reject("participating media are unsupported");
    if(s.hasLinks()) return reject("linked light/shadow transport is unsupported");
    auto check=[&](const Primitive& p) {
        if(p.shape!=Shape::Triangle && p.shape!=Shape::Quad && p.shape!=Shape::Sphere)
            return reject("scene contains unsupported primitive geometry");
        if(p.material<0 || size_t(p.material)>=s.materials.size())
            return reject("primitive material index is invalid");
        const Kind kind=s.materials[p.material].kind;
        if(kind!=Kind::Diffuse && kind!=Kind::Light && kind!=Kind::Unlit && kind!=Kind::GGX)
            return reject("scene contains unsupported material");
        return true;
    };
    if(selected) {
        for(int i:*selected) if(!check(s.primitives[size_t(i)])) return false;
    } else {
        for(const Primitive& p:s.primitives) if(!check(p)) return false;
    }
    return true;
}

bool preflightProjection(const Scene& s,const CameraFrame& frame,std::string* reason,
                         const std::vector<int>* selected) {
    auto check=[&](const Primitive& p) {
        if(p.shape==Shape::Sphere) {
            const double cz=dot(p.p-frame.eye,frame.forward);
            if(cz+p.radius<=1e-7) return true;
            if(cz-p.radius<=1e-7) {
                if(reason) *reason="sphere crosses camera near plane";
                return false;
            }
            return true;
        }
        const Vec v[4]={p.p,p.p+p.u,p.p+p.v,p.p+p.u+p.v};
        const int count=p.shape==Shape::Quad?4:3;
        for(int i=0;i<count;i++) if(!(dot(v[i]-frame.eye,frame.forward)>1e-7)) {
            if(reason) *reason="polygon crosses camera near plane";
            return false;
        }
        return true;
    };
    if(selected) {
        for(int i:*selected) if(!check(s.primitives[size_t(i)])) return false;
    } else {
        for(const Primitive& p:s.primitives) if(!check(p)) return false;
    }
    return true;
}

bool projectedBoundsOverlap(const Box& box,const CameraFrame& frame,const CpuPrimaryRegion& region) {
    double minX=std::numeric_limits<double>::infinity(),maxX=-minX;
    double minY=std::numeric_limits<double>::infinity(),maxY=-minY;
    for(int ix=0;ix<2;ix++) for(int iy=0;iy<2;iy++) for(int iz=0;iz<2;iz++) {
        const Vec p{ix?box.hi.x:box.lo.x,iy?box.hi.y:box.lo.y,iz?box.hi.z:box.lo.z};
        const Vec d=p-frame.eye;
        const double z=dot(d,frame.forward);
        // A box meeting the eye/near plane may project across the whole image.
        if(!(z>1e-7)) return true;
        const double x=(dot(d,frame.right)/(z*frame.scale)+1)*.5*frame.width;
        const double y=(1-dot(d,frame.up)/(z*frame.scale*frame.height/frame.width))*.5*frame.height;
        minX=std::min(minX,x); maxX=std::max(maxX,x);
        minY=std::min(minY,y); maxY=std::max(maxY,y);
    }
    constexpr double eps=1e-9;
    return maxX+eps>=region.x && minX-eps<=region.x+region.width &&
           maxY+eps>=region.y && minY-eps<=region.y+region.height;
}

std::vector<int> primitivesForRegion(const Scene& s,const CameraFrame& frame,const CpuPrimaryRegion& region,
                                     size_t& stackBytes,uint64_t& nodesVisited) {
    std::vector<int> selected;
    if(s.nodes.empty() || s.order.empty()) {
        selected.resize(s.primitives.size());
        for(size_t i=0;i<selected.size();i++) selected[i]=int(i);
        return selected;
    }
    std::vector<int> stack{0};
    while(!stack.empty()) {
        const int id=stack.back(); stack.pop_back();
        if(id<0 || size_t(id)>=s.nodes.size()) continue;
        ++nodesVisited;
        const Node& node=s.nodes[size_t(id)];
        if(!projectedBoundsOverlap(node.box,frame,region)) continue;
        if(node.left<0) {
            for(int i=node.begin;i<node.end;i++) selected.push_back(s.order[size_t(i)]);
        } else { stack.push_back(node.left); stack.push_back(node.right); }
    }
    stackBytes=stack.capacity()*sizeof(int);
    return selected;
}
} // namespace

bool buildCpuPrimaryBuffer(const Scene& s,CpuPrimaryBuffer& out,bool preflight,std::string* reason,
                           const CpuPrimaryRegion* requestedRegion,bool identifySharedEdges,
                           double sampleX,double sampleY,size_t maxProjectedPrimitives) {
    out={};
    if(reason) reason->clear();
    const CpuPrimaryRegion region=requestedRegion?*requestedRegion:CpuPrimaryRegion{0,0,s.width,s.height};
    if(region.x<0 || region.y<0 || region.width<=0 || region.height<=0 ||
       region.x+region.width>s.width || region.y+region.height>s.height ||
       !std::isfinite(sampleX) || !std::isfinite(sampleY) || sampleX<0 || sampleX>=1 || sampleY<0 || sampleY>=1) {
        if(reason) *reason="candidate region or sample offset is invalid";
        return false;
    }
    const CameraFrame frame=makeCameraFrame(s);
    std::vector<int> selected;
    size_t stackBytes=0;
    if(requestedRegion) selected=primitivesForRegion(s,frame,region,stackBytes,out.bvhNodesVisited);
    const std::vector<int>* selectedPtr=requestedRegion?&selected:nullptr;
    if(selectedPtr) out.geometryPrimitivesScanned=selected.size();
    if(maxProjectedPrimitives && selectedPtr && selected.size()>maxProjectedPrimitives) {
        if(reason) *reason="raster gate: projected primitive candidates exceed one quarter of region pixels";
        return false;
    }
    if(!supported(s,reason,selectedPtr)) return false;
    if(preflight && !preflightProjection(s,frame,reason,selectedPtr)) return false;
    out.x0=region.x; out.y0=region.y; out.width=region.width; out.height=region.height;
    out.pixels.assign(size_t(region.width)*size_t(region.height),{});
    out.candidateBytes=out.pixels.capacity()*sizeof(CpuPrimaryPixel);
    out.peakScratchBytes=selected.capacity()*sizeof(int)+stackBytes;

    size_t edgeCount=0;
    if(identifySharedEdges) for(const Primitive& p:s.primitives)
        if(p.shape==Shape::Triangle) edgeCount+=3;
        else if(p.shape==Shape::Quad) edgeCount+=6;
    std::vector<EdgeKey> edgeUse;
    edgeUse.reserve(edgeCount);
    if(identifySharedEdges) for(const Primitive& p:s.primitives) {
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
    out.peakScratchBytes=std::max(out.peakScratchBytes,
                                  selected.capacity()*sizeof(int)+edgeUse.capacity()*sizeof(EdgeKey));
    auto isSharedEdge=[&](const EdgeKey& key) {
        if(!identifySharedEdges) return false;
        const auto range=std::equal_range(edgeUse.begin(),edgeUse.end(),key);
        return range.second-range.first>1;
    };

    const size_t primitiveCount=selectedPtr?selectedPtr->size():s.primitives.size();
    out.geometryPrimitivesScanned=primitiveCount;
    for(size_t item=0;item<primitiveCount;item++) {
        const size_t primitiveIndex=selectedPtr?size_t((*selectedPtr)[item]):item;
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
            const int x0=std::max(region.x,int(std::ceil(sx0-sampleX)));
            const int x1=std::min(region.x+region.width-1,int(std::floor(sx1-sampleX)));
            const int y0=std::max(region.y,int(std::ceil(sy0-sampleY)));
            const int y1=std::min(region.y+region.height-1,int(std::floor(sy1-sampleY)));
            for(int y=y0;y<=y1;y++) for(int x=x0;x<=x1;x++) {
                CpuPrimaryPixel& px=out.pixels[size_t(y-region.y)*region.width+(x-region.x)];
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
            const int x0=std::max(region.x,int(std::ceil(std::min({sx[0],sx[1],sx[2]})-sampleX)));
            const int x1=std::min(region.x+region.width-1,int(std::floor(std::max({sx[0],sx[1],sx[2]})-sampleX)));
            const int y0=std::max(region.y,int(std::ceil(std::min({sy[0],sy[1],sy[2]})-sampleY)));
            const int y1=std::min(region.y+region.height-1,int(std::floor(std::max({sy[0],sy[1],sy[2]})-sampleY)));
            for(int y=y0;y<=y1;y++) for(int x=x0;x<=x1;x++) {
                const double px=x+sampleX,py=y+sampleY;
                double b[3];
                b[1]=((px-sx[0])*(sy[2]-sy[0])-(py-sy[0])*(sx[2]-sx[0]))/area;
                b[2]=((sx[1]-sx[0])*(py-sy[0])-(sy[1]-sy[0])*(px-sx[0]))/area;
                b[0]=1-b[1]-b[2];
                constexpr double edgeEps=2e-12;
                if(b[0]<-edgeEps || b[1]<-edgeEps || b[2]<-edgeEps) continue;
                CpuPrimaryPixel& dst=out.pixels[size_t(y-region.y)*region.width+(x-region.x)];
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
    if(!s.opacityPixels.empty() && p.shape!=Shape::Sphere) {
        const Material& material=s.materials[p.material];
        // A rejected alpha candidate must let the caller retry the whole BVH;
        // another opaque primitive may be visible behind this surface.
        if(s.sampleOpacity(hit.uv[0]*material.uvScale[0]+material.uvOffset[0],
                           hit.uv[1]*material.uvScale[1]+material.uvOffset[1])<s.opacityThreshold)
            return false;
    }
    return true;
}

} // namespace rt
