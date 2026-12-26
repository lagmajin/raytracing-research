#include "bvh8_kernel.hpp"

namespace rt {
unsigned intervalMask8(const Small8& n,const IntervalRay8& ray,double limit,double* entry) {
    return intervalMask8Impl(n,ray,limit,entry);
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
