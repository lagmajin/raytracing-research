#include "rt.hpp"
#if defined(__x86_64__) || defined(_M_X64)
#include <immintrin.h>
#endif

namespace rt {
// AVX2 is isolated to this translation unit. The caller checks OS support
// and handles zero direction components in the scalar kernel.
#if defined(__x86_64__) || defined(_M_X64)
static __m256d load4(const double* p) { return _mm256_load_pd(p); }
static __m256d load4(const float* p) { return _mm256_cvtps_pd(_mm_load_ps(p)); }
#endif
template<class T> static unsigned maskKernel(const Packed8<T>& n,const Ray& ray,double limit,double* entry) {
#if defined(__x86_64__) || defined(_M_X64)
    unsigned bits=0;
    for(int j=0;j<n.count;j+=4) {
        auto lo=_mm256_set1_pd(ray.lo),hi=_mm256_set1_pd(std::min(limit,ray.hi));
        for(int a=0;a<3;a++) {
            auto o=_mm256_set1_pd(ray.o[a]),d=_mm256_set1_pd(ray.d[a]);
            auto x=_mm256_div_pd(_mm256_sub_pd(load4(n.lo[a]+j),o),d);
            auto y=_mm256_div_pd(_mm256_sub_pd(load4(n.hi[a]+j),o),d);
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
        _mm256_storeu_pd(entry+j,lo);
        bits|=unsigned(_mm256_movemask_pd(_mm256_cmp_pd(lo,hi,_CMP_LE_OQ)))<<j;
    }
    return bits&((1u<<n.count)-1);
#else
    (void)n; (void)ray; (void)limit; (void)entry;
    return 0; // unreachable on non-x86 targets
#endif
}
unsigned mask8Avx(const Node8& n,const Ray& r,double t,double* e) { return maskKernel(n,r,t,e); }
unsigned mask8Avx(const Small8& n,const Ray& r,double t,double* e) { return maskKernel(n,r,t,e); }
}
