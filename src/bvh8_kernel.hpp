#pragma once
#include "rt.hpp"
#include <type_traits>
#include "bvh_interval.hpp"
#include "bvh_branch.hpp"
#if defined(__x86_64__) || defined(_M_X64)
#include <immintrin.h>
#endif

namespace rt::detail {
struct DiagonalRay {
    float nearOrigin[6],farOrigin[6],inv[8];
    explicit DiagonalRay(const Ray& r) {
        float direction[8]{};
        for(int k=0;k<6;++k) {
            int a=k/2,b=(a+1)%3;
            double sign=(k&1)?-1.:1.;
            double o=r.o[a]+sign*r.o[b], d=r.d[a]+sign*r.d[b];
            // Do not narrow a nearly parallel or ill-conditioned interval.
            double radius=(std::abs(r.o[a])+std::abs(r.o[b]))*1.e-6+1.e-25;
            nearOrigin[k]=float(o+radius);
            farOrigin[k]=float(o-radius);
            direction[k]=std::abs(d)>1.e-9*(1+std::abs(r.d[a])+std::abs(r.d[b])) ? float(d) : 0;
        }
#if defined(__AVX2__) || defined(_M_AVX2)
        // All six reciprocals in one division. Avoid exceptions on disabled lanes.
        auto d=_mm256_loadu_ps(direction);
        auto valid=_mm256_cmp_ps(d,_mm256_setzero_ps(),_CMP_NEQ_OQ);
        auto one=_mm256_set1_ps(1);
        auto inverse=_mm256_div_ps(one,_mm256_blendv_ps(one,d,valid));
        _mm256_storeu_ps(inv,_mm256_and_ps(valid,inverse));
#else
        for(int i=0;i<8;++i) inv[i]=direction[i]?1.f/direction[i]:0;
#endif
    }
};
} // namespace rt::detail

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
template<bool branches=false,class Entry>
static inline unsigned intervalMask8Impl(const Small8& n,const IntervalRay8& ray,double limit,Entry* entry,
                                        const BranchSlab* slabs=nullptr,const detail::DiagonalRay* diag=nullptr,
                                        Stats* stats=nullptr) {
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
    if constexpr(branches) {
        if(mask & n.cutLanes) {
            unsigned k=n.cut&7;
            float scale=diag->inv[k];
            if(scale!=0) {
                const auto& s=slabs[(n.cut>>3)-1];
                auto inv=_mm256_set1_ps(scale);
                auto x=_mm256_mul_ps(_mm256_sub_ps(_mm256_load_ps(s.lo),_mm256_set1_ps(diag->nearOrigin[k])),inv);
                auto y=_mm256_mul_ps(_mm256_sub_ps(_mm256_load_ps(s.hi),_mm256_set1_ps(diag->farOrigin[k])),inv);
                // Compare only. Keep original entry distances and child order.
                auto nearT=_mm256_mul_ps(_mm256_min_ps(x,y),_mm256_set1_ps(1.f-32.f*std::numeric_limits<float>::epsilon()));
                auto farT=_mm256_mul_ps(_mm256_max_ps(x,y),_mm256_set1_ps(1.f+32.f*std::numeric_limits<float>::epsilon()));
                auto outside=_mm256_or_ps(_mm256_cmp_ps(nearT,hi,_CMP_GT_OQ),_mm256_cmp_ps(farT,lo,_CMP_LT_OQ));
                unsigned culled=mask&unsigned(_mm256_movemask_ps(outside));
                ++stats->branchQueries;
                if(culled) {
                    for(unsigned bits=culled;bits;bits&=bits-1) ++stats->branchRejected;
                    mask&=~culled;
                }
            }
        }
    }
    if constexpr(std::is_same_v<Entry,float>) _mm256_storeu_ps(entry,lo);
    else {
        _mm256_storeu_pd(entry,_mm256_cvtps_pd(_mm256_castps256_ps128(lo)));
        _mm256_storeu_pd(entry+4,_mm256_cvtps_pd(_mm256_extractf128_ps(lo,1)));
    }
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
