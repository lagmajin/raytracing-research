#pragma once
#include "rt.hpp"
#include "bvh_occupancy.hpp"
#if defined(_MSC_VER)
#include <intrin.h>
#endif

namespace rt::detail {
inline int highestLane(unsigned mask) {
#if defined(_MSC_VER)
    unsigned long bit;
    _BitScanReverse(&bit,mask);
    return int(bit);
#elif defined(__clang__) || defined(__GNUC__)
    return int(sizeof(unsigned)*8-1)-__builtin_clz(mask);
#else
    int bit=0;
    while(mask>>=1) ++bit;
    return bit;
#endif
}

// The distance predicates are shared by the full and deferred payloads.
// Preserve the operation order and inclusive endpoints of the scalar solver.
inline bool sphereDistance(const Primitive& p,const Ray& r,double& t) {
    Vec oc=r.o-p.p;
    double a=dot(r.d,r.d), b=dot(oc,r.d), c=dot(oc,oc)-p.radius*p.radius;
    double disc=b*b-a*c;
    if(disc<0 || a==0) return false;
    double q=-b-std::copysign(std::sqrt(disc),b);
    double t0=q==0 ? -b/a : q/a, t1=q==0 ? t0 : c/q;
    if(t0>t1) std::swap(t0,t1);
    double d=t0>=r.lo ? t0 : t1;
    if(d<r.lo || d>std::min(r.hi,t)) return false;
    t=d;
    return true;
}

struct FaceCoordinates {
    double s,q,det;

    std::array<double,2> uv(const Primitive& p) const {
        if(std::abs(det)<1e-30) return p.uv0;
        return {p.uv0[0]+s*p.uvU[0]+q*p.uvV[0],p.uv0[1]+s*p.uvU[1]+q*p.uvV[1]};
    }
    Vec shadingNormal(const Primitive& p,Vec geometric) const {
        if(!p.hasNormals || std::abs(det)<1e-30) return geometric;
        Vec n=unit(p.normal0+p.normalU*s+p.normalV*q);
        return dot(n,geometric)<0 ? -n : n;
    }
};

// Classify relative to the rounded scalar quotients, not to an exact
// intersection of a real-valued triangle. Never use a sign alone to reject
// a tiny negative numerator: division can turn it into an accepted -0.
enum class FaceClass { Outside, Inside, Divide };
inline FaceClass classifyFace(double u,double v,double det,bool triangle) {
    if(!(det>=1.e-100 && det<=1.e100)) return FaceClass::Divide;
    constexpr double e=8*std::numeric_limits<double>::epsilon();
    const double upper=det*(1+e);
    if(u < -1.e-200 || v < -1.e-200 || u>upper || v>upper)
        return FaceClass::Outside;
    if(!(u>=0 && v>=0)) return FaceClass::Divide;
    if(triangle) {
        double sum=u+v;
        if(sum>upper) return FaceClass::Outside;
        if(sum<=det*(1-e)) return FaceClass::Inside;
    } else if(u<=det && v<=det) return FaceClass::Inside;
    return FaceClass::Divide;
}

template<class Geometry>
inline bool faceDistanceImpl(const Geometry& prim,Shape shape,const Ray& r,double& t,const FaceData* data,
                         Vec* normal,FaceCoordinates* coords=nullptr,Stats* guard=nullptr,
                         const LeafMask* mask=nullptr,Stats* counters=nullptr) {
    const auto& u=prim.u;
    const auto& v=prim.v;
    Vec cr=data ? data->cr : cross(u,v);
    double denom=dot(cr,r.d);
    if(denom==0) return false;
    double d=dot(prim.p-r.o,cr)/denom;
    if(d<r.lo || d>std::min(r.hi,t)) return false;
    Vec w=r.o+r.d*d-prim.p;
    double wu=dot(w,u), wv=dot(w,v);
    if(mask && mask->bits!=~uint64_t(0)) {
        ++counters->maskQueries;
        if(emptyCell(*mask,wu,wv)) {
            ++counters->maskRejected;
            return false;
        }
    }
    double uu=data ? data->uu : dot(u,u), uv=data ? data->uv : dot(u,v);
    double vv=data ? data->vv : dot(v,v);
    double det=data ? data->det : uu*vv-uv*uv;
    double numU=wu*vv-wv*uv,numV=wv*uu-wu*uv;
    if(guard) {
        FaceClass state=classifyFace(numU,numV,det,shape==Shape::Triangle);
        if(state==FaceClass::Outside) {
            ++guard->faceOutside;
            return false;
        }
        if(state==FaceClass::Inside && !normal && !coords) {
            ++guard->faceInside;
            t=d;
            return true;
        }
        ++guard->faceDivided;
    }
    double s=numU/det,q=numV/det;
    if(s<0 || s>1 || q<0 || q>1) return false;
    if(shape==Shape::Triangle && s+q>1) return false;
    t=d;
    if(normal) *normal=data ? data->normal : cr/std::sqrt(dot(cr,cr));
    if(coords) *coords={s,q,det};
    return true;
}
inline bool faceDistance(const Primitive& prim,const Ray& r,double& t,const FaceData* data,
                         Vec* normal,FaceCoordinates* coords=nullptr,Stats* guard=nullptr) {
    return faceDistanceImpl(prim,prim.shape,r,t,data,normal,coords,guard);
}
inline bool leafDistance(const LeafFace& p,Shape shape,const Ray& r,double& t,Stats* guard) {
    const FaceData data{p.cr,{},p.uu,p.uv,p.vv,p.det};
    return faceDistanceImpl(p,shape,r,t,&data,nullptr,nullptr,guard);
}
} // namespace rt::detail
