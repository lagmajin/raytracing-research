// AVX2 packet evaluation of the existing path Sobol integer sampler.
#include "camera2d.h"
#include <immintrin.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdint>
#include <vector>

using V = __m256i;
static V splat(uint32_t x) { return _mm256_set1_epi32(static_cast<int>(x)); }
static V hash8(V x) {
    x=_mm256_xor_si256(x,_mm256_srli_epi32(x,16));
    x=_mm256_mullo_epi32(x,splat(0x7feb352du));
    x=_mm256_xor_si256(x,_mm256_srli_epi32(x,15));
    x=_mm256_mullo_epi32(x,splat(0x846ca68bu));
    return _mm256_xor_si256(x,_mm256_srli_epi32(x,16));
}
static V sobol8(int first, unsigned dim, uint32_t key) {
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
    return _mm256_or_si256(_mm256_slli_epi32(y,15),
        _mm256_and_si256(hash8(_mm256_xor_si256(splat(salt),prefix)),splat(32767)));
}

constexpr int pixels=128, dims=28, samples=256;
static void generate(std::vector<uint32_t>& out,bool packet) {
    size_t i=0;
    for(unsigned p=0;p<pixels;p++) {
        uint32_t key=camera2d::cameraHash(p^camera2d::cameraHash(42));
        for(unsigned d=0;d<dims;d++) {
            if(packet) {
                for(int s=0;s<samples;s+=8) {
                    V v=sobol8(s,d,key);
                    _mm256_storeu_si256(reinterpret_cast<V*>(out.data()+i),v);
                    i+=8;
                }
            } else for(int s=0;s<samples;s++) out[i++]=camera2d::pathSobol(s,d,key);
        }
    }
}
int main() {
    std::vector<uint32_t> scalar(pixels*dims*samples),packet(scalar.size());
    generate(scalar,false); generate(packet,true);
    if(scalar!=packet) { std::fprintf(stderr,"packet mismatch\n"); return 1; }
    using Clock=std::chrono::steady_clock;
    std::printf("{\"values\":%zu,\"rounds\":[",scalar.size());
    for(int r=0;r<9;r++) {
        double ms[2]{};
        for(int j=0;j<2;j++) {
            bool mode=bool(j^(r&1));
            auto t=Clock::now();
            generate(mode?packet:scalar,mode);
            ms[mode]=std::chrono::duration<double,std::milli>(Clock::now()-t).count();
        }
        if(scalar!=packet) return 2;
        std::printf("%s{\"scalar_ms\":%.6f,\"avx2_ms\":%.6f}",r?",":"",ms[0],ms[1]);
    }
    std::puts("]}");
}
