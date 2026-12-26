#pragma once
#include "rt.hpp"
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

inline bool faceDistance(const Primitive& prim,const Ray& r,double& t,const FaceData* data,Vec* normal) {
    const auto& u=prim.u;
    const auto& v=prim.v;
    Vec cr=data ? data->cr : cross(u,v);
    double denom=dot(cr,r.d);
    if(denom==0) return false;
    double d=dot(prim.p-r.o,cr)/denom;
    if(d<r.lo || d>std::min(r.hi,t)) return false;
    Vec w=r.o+r.d*d-prim.p;
    double uu=data ? data->uu : dot(u,u), uv=data ? data->uv : dot(u,v);
    double vv=data ? data->vv : dot(v,v), wu=dot(w,u), wv=dot(w,v);
    double det=data ? data->det : uu*vv-uv*uv;
    double s=(wu*vv-wv*uv)/det, q=(wv*uu-wu*uv)/det;
    if(s<0 || s>1 || q<0 || q>1) return false;
    if(prim.shape==Shape::Triangle && s+q>1) return false;
    t=d;
    if(normal) *normal=data ? data->normal : cr/std::sqrt(dot(cr,cr));
    return true;
}
} // namespace rt::detail
