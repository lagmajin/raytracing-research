#include "rt.hpp"
#include "camera2d.h"
#if defined(__x86_64__) || defined(_M_X64)
#include <immintrin.h>
#define RT_SOBOL_X86 1
#endif

namespace rt {
#ifdef RT_SOBOL_X86
using V=__m256i;
static V splat(uint32_t x) { return _mm256_set1_epi32(static_cast<int>(x)); }
static V hash8(V x) {
    x=_mm256_xor_si256(x,_mm256_srli_epi32(x,16));
    x=_mm256_mullo_epi32(x,splat(0x7feb352du));
    x=_mm256_xor_si256(x,_mm256_srli_epi32(x,15));
    x=_mm256_mullo_epi32(x,splat(0x846ca68bu));
    return _mm256_xor_si256(x,_mm256_srli_epi32(x,16));
}
#endif
// Caller checks AVX2 and OS support. Samples are in [0,255].
void pathSobolPacket8(uint32_t first,unsigned dim,uint32_t key,uint32_t* out) {
#ifdef RT_SOBOL_X86
    V s=_mm256_add_epi32(splat(first),_mm256_setr_epi32(0,1,2,3,4,5,6,7));
    V g=_mm256_xor_si256(s,_mm256_srli_epi32(s,1)), x=_mm256_setzero_si256();
    for(int j=0;j<8;j++) {
        V mask=_mm256_sub_epi32(_mm256_setzero_si256(),
                               _mm256_and_si256(_mm256_srlv_epi32(g,splat(j)),splat(1)));
        x=_mm256_xor_si256(x,_mm256_and_si256(mask,splat(camera2d::directions[dim][j])));
    }
    uint32_t salt=camera2d::cameraHash(key^camera2d::cameraHash(dim+73u));
    V prefix=splat(1), y=_mm256_setzero_si256();
    for(int j=0;j<8;j++) {
        V bit=_mm256_srli_epi32(x,31);
        V flip=_mm256_srli_epi32(hash8(_mm256_xor_si256(splat(salt),prefix)),31);
        y=_mm256_or_si256(_mm256_slli_epi32(y,1),_mm256_xor_si256(bit,flip));
        prefix=_mm256_or_si256(_mm256_slli_epi32(prefix,1),bit);
        x=_mm256_slli_epi32(x,1);
    }
    V result=_mm256_or_si256(_mm256_slli_epi32(y,15),
        _mm256_and_si256(hash8(_mm256_xor_si256(splat(salt),prefix)),splat(32767)));
    _mm256_storeu_si256(reinterpret_cast<V*>(out),result);
#else
    for(unsigned i=0;i<8;i++) out[i]=camera2d::pathSobol(first+i,dim,key);
#endif
}
}
