// Compare aligned packet construction using precomputed low Gray-code lanes.
#include "rt.hpp"
#include "camera2d.h"
#include <immintrin.h>
#include <chrono>
#include <cstdio>
#include <vector>

using V=__m256i;
static V splat(uint32_t x) { return _mm256_set1_epi32(static_cast<int>(x)); }
static V hash8(V x) {
    x=_mm256_xor_si256(x,_mm256_srli_epi32(x,16));
    x=_mm256_mullo_epi32(x,splat(0x7feb352du));
    x=_mm256_xor_si256(x,_mm256_srli_epi32(x,15));
    x=_mm256_mullo_epi32(x,splat(0x846ca68bu));
    return _mm256_xor_si256(x,_mm256_srli_epi32(x,16));
}
struct LowLanes {
    alignas(32) uint32_t x[28][8]{};
    LowLanes() {
        for(unsigned d=0;d<28;d++) for(unsigned lane=0;lane<8;lane++) {
            unsigned gray=lane^(lane>>1);
            for(unsigned j=0;j<3;j++) if(gray&(1u<<j)) x[d][lane]^=camera2d::directions[d][j];
        }
    }
};
static const LowLanes low;
static void original(unsigned first,unsigned dim,uint32_t key,uint32_t* out) {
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
}
static void tuned(unsigned first,unsigned dim,uint32_t key,uint32_t* out) {
    // first is aligned to 8. Gray(first+lane) = Gray(first) XOR Gray(lane).
    unsigned gray=first^(first>>1), base=0;
    for(unsigned j=2;j<8;j++) if(gray&(1u<<j)) base^=camera2d::directions[dim][j];
    V x=_mm256_xor_si256(_mm256_load_si256(reinterpret_cast<const V*>(low.x[dim])),splat(base));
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
}
constexpr unsigned pixels=1024;
static void generate(std::vector<uint32_t>& out,unsigned samples,int mode) {
    size_t i=0;
    for(unsigned p=0;p<pixels;p++) {
        uint32_t key=camera2d::cameraHash(p^camera2d::cameraHash(42));
        for(unsigned d=0;d<28;d++) for(unsigned s=0;s<samples;s+=8) {
            if(mode==0) for(unsigned j=0;j<8;j++) out[i+j]=camera2d::pathSobol(s+j,d,key);
            else if(mode==1) original(s,d,key,out.data()+i);
            else if(mode==2) tuned(s,d,key,out.data()+i);
            else rt::pathSobolPacket8(s,d,key,out.data()+i);
            i+=8;
        }
    }
}
int main() {
    using Clock=std::chrono::steady_clock;
    std::printf("[");
    for(unsigned n:{8u,32u,64u,256u}) {
        std::vector<uint32_t> a(pixels*28*n),b(a.size());
        generate(a,n,0);
        for(int mode=1;mode<=3;mode++) {
            generate(b,n,mode);
            if(a!=b) { std::fprintf(stderr,"mismatch\n"); return 1; }
        }
        size_t pos=0;
        for(unsigned p=0;p<pixels;p++) for(unsigned d=0;d<28;d++)
            for(unsigned s=0;s<n;s+=8) {
                uint32_t block[8];
                rt::pathSobolPacket8(s,d,camera2d::cameraHash(p^camera2d::cameraHash(42)),block);
                for(unsigned j=0;j<8;j++) if(a[pos++]!=block[j]) return 3;
            }
        std::printf("%s{\"samples\":%u,\"rounds\":[",n==8?"":",",n);
        for(int r=0;r<7;r++) {
            double ms[4]{};
            for(int j=0;j<4;j++) {
                int mode=(j+r)%4;
                auto start=Clock::now(); generate(b,n,mode);
                ms[mode]=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
            }
            if(a!=b) return 2;
            std::printf("%s[%.6f,%.6f,%.6f,%.6f]",r?",":"",ms[0],ms[1],ms[2],ms[3]);
        }
        std::printf("]}");
    }
    std::puts("]");
}
