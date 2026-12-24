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
unsigned mask8Inv(const Small8& n,const Ray& r,Vec inv,double t,double* e) {
    return maskKernel<true>(n,r,t,e,inv);
}
unsigned mask8Inv(const Tiled8& n,const Ray& r,Vec inv,double t,double* e) {
    return maskKernel<true>(n,r,t,e,inv);
}
unsigned mask8Avx(const Tiled8& n,const Ray& r,double t,double* e) { return maskKernel(n,r,t,e); }
unsigned mask8Avx(const Node8& n,const Ray& r,double t,double* e) { return maskKernel(n,r,t,e); }
unsigned mask8Avx(const Small8& n,const Ray& r,double t,double* e) { return maskKernel(n,r,t,e); }
}

namespace rt {
unsigned sphereMask(const Sphere4& s,const Ray& r,double limit,bool filter,double guardThreshold,
                    double* t,unsigned* fallback) {
#if defined(__x86_64__) || defined(_M_X64)
    auto splat=[](double d){return _mm256_set1_pd(d);};
    const auto x=_mm256_sub_pd(splat(r.o.x),load4(s.x));
    const auto y=_mm256_sub_pd(splat(r.o.y),load4(s.y));
    const auto z=_mm256_sub_pd(splat(r.o.z),load4(s.z));
    const auto a=splat(dot(r.d,r.d));
    if(dot(r.d,r.d)==0) return 0;
    const auto b=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(x,splat(r.d.x)),
        _mm256_mul_pd(y,splat(r.d.y))),_mm256_mul_pd(z,splat(r.d.z)));
    const auto c=_mm256_sub_pd(_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(x,x),
        _mm256_mul_pd(y,y)),_mm256_mul_pd(z,z)),load4(s.r2));
    const auto disc=_mm256_sub_pd(_mm256_mul_pd(b,b),_mm256_mul_pd(a,c));
    const auto zero=_mm256_setzero_pd();
    const auto valid=_mm256_cmp_pd(disc,zero,_CMP_GE_OQ);
    unsigned bits=_mm256_movemask_pd(valid);
    if(fallback) {
        const auto sign=_mm256_set1_pd(-0.);
        auto scale=_mm256_add_pd(_mm256_andnot_pd(sign,_mm256_mul_pd(b,b)),
                                 _mm256_andnot_pd(sign,_mm256_mul_pd(a,c)));
        auto nearZero=_mm256_andnot_pd(sign,disc);
        auto sensitive=_mm256_cmp_pd(nearZero,_mm256_mul_pd(scale,_mm256_set1_pd(guardThreshold)),_CMP_LE_OQ);
        *fallback=unsigned(_mm256_movemask_pd(sensitive));
        bits|=*fallback;
    }
    if(filter || !bits) return bits;
    const auto sign=splat(-0.);
    const auto root=_mm256_sqrt_pd(_mm256_max_pd(zero,disc));
    const auto q=_mm256_sub_pd(_mm256_xor_pd(b,sign),_mm256_or_pd(root,_mm256_and_pd(sign,b)));
    const auto repeated=_mm256_cmp_pd(q,zero,_CMP_EQ_OQ);
    const auto d0=_mm256_div_pd(q,a);
    const auto d1=_mm256_blendv_pd(_mm256_div_pd(c,_mm256_blendv_pd(q,splat(1),repeated)),d0,repeated);
    const auto nearT=_mm256_min_pd(d0,d1),farT=_mm256_max_pd(d0,d1);
    const auto pick=_mm256_blendv_pd(nearT,farT,_mm256_cmp_pd(nearT,splat(r.lo),_CMP_LT_OQ));
    _mm256_storeu_pd(t,pick);
    return bits & _mm256_movemask_pd(_mm256_and_pd(_mm256_cmp_pd(pick,splat(r.lo),_CMP_GE_OQ),
        _mm256_cmp_pd(pick,splat(std::min(r.hi,limit)),_CMP_LE_OQ)));
#else
    (void)s; (void)r; (void)limit; (void)filter; (void)guardThreshold; (void)t; (void)fallback;
    return 0;
#endif
}
}
