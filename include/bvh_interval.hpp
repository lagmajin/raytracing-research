#pragma once
#include "rt.hpp"

namespace rt {

// Enclose a double ray for use with outward-rounded compact bounds.
// The radius is applied BEFORE subtraction. Padding only t cannot
// recover a lost difference at a large translated origin.
struct IntervalRay8 {
    float originLo[3],originHi[3],inverse[3],tMin;

    static bool supported(const Box& root) {
        for(int a=0;a<3;++a)
            if(!(root.lo[a]>=-1e10 && root.hi[a]<=1e10)) return false;
        return true;
    }
    bool prepare(const Ray& ray) {
        if(!(ray.lo>=1e-20 && ray.lo<=1e20)) return false;
        tMin=float(ray.lo);
        for(int a=0;a<3;a++) {
            double d=std::abs(ray.d[a]);
            if(!(std::abs(ray.o[a])<=1e10 && d>=1e-10 && d<=1e10)) return false;
            float o=float(ray.o[a]);
            float radius=std::abs(o)*(2*std::numeric_limits<float>::epsilon())+1.e-30f;
            originLo[a]=o-radius;
            originHi[a]=o+radius;
            inverse[a]=float(1./ray.d[a]);
        }
        return true;
    }
};

// Only call from the AVX2 path with a successfully prepared ray.
unsigned intervalMask8(const Small8& n,const IntervalRay8& ray,double limit,double* entry);
// Specialized distance-only walk for single-primitive compact leaves.
void walkSingle8(const Scene& scene,const Ray& ray,Hit& hit,Stats& stats,bool any,
                 Vec inv,const IntervalRay8* interval);
} // namespace rt
