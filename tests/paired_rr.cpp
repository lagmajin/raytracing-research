// Standalone C++17 check of the shared shader lottery.
// clang++ -std=c++17 -O2 tests/paired_rr.cpp -o paired_rr
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
using uint = std::uint32_t;
using std::ceil;
static float clamp(float x, double lo, double hi) {
    return std::clamp(x, float(lo), float(hi));
}
// Identity exposes each possible top-23-bit ticket exactly once as
// key sweeps the grid. This tests pairing, not the GPU hash quality.
#define RR_HASH(x) (x)
#include "../include/paired_rr.inc"

int main() {
    constexpr uint N = 1u << 23;
    for(float q : {0.f, 0.00000001f, 0.33f, 0.5f, 0.625f, 0.8125f, 1.f}) {
        uint a=0, b=0, both=0;
        const uint slots=uint(std::ceil(q*N));
        for(uint i=0; i<N; ++i) {
            float x=pairedSurvival(i<<9, 2, 3, q);
            float y=pairedSurvival(i<<9, 3, 3, q);
            if((x && x*N!=slots) || (y && y*N!=slots)) return 1;
            a+=x>0; b+=y>0; both+=x>0 && y>0;
        }
        if(a!=slots || b!=slots || both!=2*slots-std::min(N,2*slots)) return 2;
        std::printf("q=%g slots=%u both=%u OK\n",q,a,both);
    }
}
