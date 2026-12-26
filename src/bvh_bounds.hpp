#pragma once
#include "rt.hpp"

namespace rt::detail {
inline bool boxEntry(const Box& box,const Ray& r,double limit,double& entry) {
    double near=r.lo, far=std::min(r.hi,limit);
    for(int i=0;i<3;++i) {
        if(r.d[i]==0) {
            if(r.o[i]<box.lo[i] || r.o[i]>box.hi[i]) return false;
            continue;
        }
        double a=(box.lo[i]-r.o[i])/r.d[i], b=(box.hi[i]-r.o[i])/r.d[i];
        if(a>b) std::swap(a,b);
        // Enlarge the far endpoint to reduce false negatives at grazing intersections.
        b=std::nextafter(b,INFINITY);
        near=std::max(near,a); far=std::min(far,b);
        if(near>far) return false;
    }
    entry=near;
    return near<=far;
}

// Reciprocal multiplication is restricted to directions and positive t
// ranges where rounding is normal for every endpoint that can still win.
// Shorter subnormal endpoints cannot reach ray.lo. Zero axes use division
// with the explicit parallel-inside test above.
inline bool rayInverse(const Ray& ray,Vec& inv) {
    if(!(ray.lo>=1e-100 && ray.lo<=1e100)) return false;
    for(int a=0;a<3;a++)
        if(!(std::abs(ray.o[a])<=1e100 && std::abs(ray.d[a])>=1e-100 &&
             std::abs(ray.d[a])<=1e100)) return false;
    inv={1/ray.d.x,1/ray.d.y,1/ray.d.z};
    return true;
}

inline bool bounded(const Box& box) {
    for(int a=0;a<3;++a)
        if(!(box.lo[a]>=-1e100 && box.hi[a]<=1e100)) return false;
    return true;
}

// Share the conservative entry convention with the compact AVX2 slab test.
// Slack covers inverse and product rounding on both ends and the extra ULP
// of the reference far endpoint. Always retain this widened entry on stack.
inline bool reciprocalEntry(const Box& box,const Ray& ray,Vec inv,double limit,double& entry) {
    double lo=ray.lo,hi=std::min(ray.hi,limit);
    for(int i=0;i<3;++i) {
        double a=(box.lo[i]-ray.o[i])*inv[i], b=(box.hi[i]-ray.o[i])*inv[i];
        lo=std::max(lo,std::min(a,b));
        hi=std::min(hi,std::max(a,b));
    }
    entry=lo*(1.-16.*std::numeric_limits<double>::epsilon());
    return entry<=hi;
}
} // namespace rt::detail
