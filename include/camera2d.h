// Shared integer operations for CPU and Shader Model 6.5. No lookup tables.
#ifdef __cplusplus
#pragma once
#include <cstdint>
#include <cmath>
namespace camera2d {
using uint=std::uint32_t;
#endif
inline uint cameraHash(uint x) {
    x ^= x >> 16; x *= 0x7feb352du; x ^= x >> 15;
    x *= 0x846ca68bu; return x ^ (x >> 16);
}
// Follow just one item through Fisher-Yates swaps.
inline uint cameraPermute(uint x,uint side,uint key) {
    for(uint k=side;k>1;k--) {
        uint j=cameraHash(key^k)%k;
        if(x==k-1) x=j;
        else if(x==j) x=k-1;
    }
    return x;
}
// One point per square and one per 1D projection bin. CMJ shares a
// permutation along each axis, MJ uses distinct ones per row/column.
inline uint cameraBin(uint s,uint side,uint axis,uint correlated,uint key) {
    uint i=s%side, j=s/side;
    uint major=axis!=0 ? j : i;
    uint minor=axis!=0 ? i : j;
    uint salt=axis!=0 ? 0x37cf19adu : 0xc89a183bu;
    uint seed2=cameraHash(key^salt^(correlated!=0 ? 0u : major));
    return major*side+cameraPermute(minor,side,seed2);
}
// First two Sobol dimensions in Gray-code order, nested binary flips
// keyed by the original higher-bit prefix. Return 23 bits for FP32 centers.
inline uint cameraSobol(uint s,uint axis,uint key) {
    uint gray=s^(s>>1), direction=0x80000000u, x=0;
    while(gray!=0) {
        if((gray&1u)!=0) x^=direction;
        gray>>=1;
        direction=axis!=0 ? (direction^(direction>>1)) : direction>>1;
    }
    uint result=0, prefix=1;
    uint seed2=cameraHash(key^(axis!=0 ? 0x786d23abu : 0x89ab47bdu));
    for(uint i=0;i<23;i++) {
        uint bit=x>>31;
        result=(result<<1)|(bit^(cameraHash(seed2^prefix)>>31));
        prefix=(prefix<<1)|bit;
        x<<=1;
    }
    return result;
}
#include "path_directions.inc"
// For s < 16 the first four direction numbers suffice. Preserve
// dyadic cells by a digital shift, then jitter inside each cell.
inline uint shiftCell(uint s,uint dim,uint key,uint word) {
    uint salt=cameraHash(key^cameraHash(dim+173u));
    return (((word^salt)>>28)<<19)|(cameraHash(salt+0x9e3779b9u*(s+1u))&0x7ffffu);
}
inline uint pathShift(uint s,uint dim,uint key) {
    uint g=s^(s>>1), x=0;
    for(uint j=0;j<4;j++) if((g&(1u<<j))!=0) x^=directions[dim][j];
    return shiftCell(s,dim,key,x);
}
inline uint cameraShift(uint s,uint axis,uint key) {
    uint g=s^(s>>1), x=0;
    if(g&1u) x^=0x80000000u;
    if(g&2u) x^=axis!=0 ? 0xc0000000u : 0x40000000u;
    if(g&4u) x^=axis!=0 ? 0xa0000000u : 0x20000000u;
    if(g&8u) x^=axis!=0 ? 0xf0000000u : 0x10000000u;
    return shiftCell(s,28u+axis,key,x);
}
// Separate shadow strata per scattering depth, independent of execution
// order or whether any preceding segment needed a visibility test.
inline uint shadowShift(uint s,uint depth,uint key) {
    return cameraShift(s,0,key^cameraHash(0xd3c46e71u+depth));
}
// Dimensions 2..29, seven per surface bounce. Nested flips through eight
// input bits and an independent hashed suffix in each resulting interval.
inline uint pathSobol(uint s,uint dim,uint key) {
    uint gray=s^(s>>1), x=0;
    for(uint j=0;j<8;j++) {
        if((gray&(1u<<j))!=0) x^=directions[dim][j];
    }
    uint salt=cameraHash(key^cameraHash(dim+73u)), prefix=1, y=0;
    for(uint step=0;step<8;step++) {
        uint bit=x>>31;
        y=(y<<1)|(bit^(cameraHash(salt^prefix)>>31));
        prefix=(prefix<<1)|bit;
        x<<=1;
    }
    return (y<<15)|(cameraHash(salt^prefix)&32767u);
}

#ifdef __cplusplus
}
inline const char* cameraName(unsigned flags,int spp) {
    int side=int(std::sqrt(spp));
    if(flags&16384u) return spp<=8388608 ? "sobol" : "iid";
    if(flags&12288u) return side*side!=spp || side>64 ? "iid" : flags&8192u ? "cmj":"mj";
    if(flags&256u) return side*side==spp ? "strata":"iid";
    if(flags&512u) return "pair";
    return flags&128u ? "iid":"legacy";
}
#endif
