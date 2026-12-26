#pragma once
#include "rt.hpp"
#include <stdexcept>

namespace rt::detail {
// Store conservative child bounds. Refit and either packing method must
// produce the same directed rounding from the original double endpoints.
inline float outward(double x,bool lower) {
    if(!std::isfinite(x) || std::abs(x)>std::numeric_limits<float>::max())
        throw std::runtime_error("Bounds outside FP32 range");
    float y=float(x);
    if(lower ? y>x : y<x)
        y=std::nextafter(y,lower ? -std::numeric_limits<float>::infinity()
                                : std::numeric_limits<float>::infinity());
    return y;
}

inline void setBounds(Small8& dst,int j,const Box& box) {
    for(int a=0;a<3;++a) {
        dst.lo[a][j]=outward(box.lo[a],true);
        dst.hi[a][j]=outward(box.hi[a],false);
    }
}
} // namespace rt::detail
