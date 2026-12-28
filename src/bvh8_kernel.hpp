#pragma once
#include "rt.hpp"
#include "bvh_interval.hpp"
#if defined(__x86_64__) || defined(_M_X64)
#include <immintrin.h>
#endif

namespace rt {
// AVX2 is isolated to this translation unit. The caller checks OS support
// and handles zero direction components in the scalar kernel.
#if defined(__x86_64__) || defined(_M_X64)
static inline __m256d load4(const double* p) { return _mm256_load_pd(p); }
static inline __m256d load4(const float* p) { return _mm256_cvtps_pd(_mm_load_ps(p)); }
#endif
// The original coordinates of the ray are enclosed before forming signed
// differences. Reciprocal and product rounding affect both t endpoints;
// pad the positive maximum near bound once, including during stack pruning.
static inline unsigned intervalMask8Impl(const Small8& n,const IntervalRay8& ray,double limit,double* entry) {
#if defined(__x86_64__) || defined(_M_X64)
    auto lo=_mm256_set1_ps(ray.tMin);
    auto hi=_mm256_set1_ps(limit>1e21 ? INFINITY : float(limit));
    for(int a=0;a<3;++a) {
        auto inv=_mm256_set1_ps(ray.inverse[a]);
        auto x=_mm256_mul_ps(_mm256_sub_ps(_mm256_loadu_ps(n.lo[a]),_mm256_set1_ps(ray.originHi[a])),inv);
        auto y=_mm256_mul_ps(_mm256_sub_ps(_mm256_loadu_ps(n.hi[a]),_mm256_set1_ps(ray.originLo[a])),inv);
        lo=_mm256_max_ps(lo,_mm256_min_ps(x,y));
        hi=_mm256_min_ps(hi,_mm256_max_ps(x,y));
    }
    lo=_mm256_mul_ps(lo,_mm256_set1_ps(1.f-16.f*std::numeric_limits<float>::epsilon()));
    unsigned mask=unsigned(_mm256_movemask_ps(_mm256_cmp_ps(lo,hi,_CMP_LE_OQ)))&((1u<<n.count)-1);
    _mm256_storeu_pd(entry,_mm256_cvtps_pd(_mm256_castps256_ps128(lo)));
    _mm256_storeu_pd(entry+4,_mm256_cvtps_pd(_mm256_extractf128_ps(lo,1)));
    return mask;
#else
    (void)n; (void)ray; (void)limit; (void)entry;
    return 0;
#endif
}

template<bool reciprocal=false,class T> static unsigned maskKernel(const T& n,const Ray& ray,double limit,double* entry,Vec inv={}) {
#if defined(__x86_64__) || defined(_M_X64)
    unsigned bits=0;
    for(int j=0;j<n.count;j+=4) {
        auto lo=_mm256_set1_pd(ray.lo),hi=_mm256_set1_pd(std::min(limit,ray.hi));
        for(int a=0;a<3;a++) {
            auto o=_mm256_set1_pd(ray.o[a]);
            auto x=_mm256_sub_pd(load4(boundLo(n,a,j)),o);
            auto y=_mm256_sub_pd(load4(boundHi(n,a,j)),o);
            if constexpr(reciprocal) {
                auto scale=_mm256_set1_pd(inv[a]);
                x=_mm256_mul_pd(x,scale);
                y=_mm256_mul_pd(y,scale);
                lo=_mm256_max_pd(lo,_mm256_min_pd(x,y));
                hi=_mm256_min_pd(hi,_mm256_max_pd(x,y));
                continue;
            }
            auto d=_mm256_set1_pd(ray.d[a]);
            x=_mm256_div_pd(x,d);
            y=_mm256_div_pd(y,d);
            lo=_mm256_max_pd(lo,_mm256_min_pd(x,y));
            auto farT=_mm256_max_pd(x,y);
            // nextafter(farT,+inf), including -0 and both infinities.
            auto zero=_mm256_setzero_pd();
            auto negative=_mm256_cmp_pd(farT,zero,_CMP_LT_OQ);
            auto step=_mm256_or_si256(_mm256_castpd_si256(negative),_mm256_set1_epi64x(1));
            auto value=_mm256_add_pd(farT,zero);
            auto next=_mm256_castsi256_pd(_mm256_add_epi64(_mm256_castpd_si256(value),step));
            auto inf=_mm256_cmp_pd(farT,_mm256_set1_pd(INFINITY),_CMP_EQ_OQ);
            hi=_mm256_min_pd(hi,_mm256_blendv_pd(next,farT,inf));
        }
        // Enough slack for reciprocal rounding on BOTH endpoints, plus
        // the reference's one-ULP far expansion. Also use it for pruning.
        if constexpr(reciprocal)
            lo=_mm256_mul_pd(lo,_mm256_set1_pd(1.-16.*std::numeric_limits<double>::epsilon()));
        _mm256_storeu_pd(entry+j,lo);
        bits|=unsigned(_mm256_movemask_pd(_mm256_cmp_pd(lo,hi,_CMP_LE_OQ)))<<j;
    }
    return bits&((1u<<n.count)-1);
#else
    (void)inv; (void)n; (void)ray; (void)limit; (void)entry;
    return 0; // unreachable on non-x86 targets
#endif
}
 } // namespace rt
