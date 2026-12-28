#pragma once
#include "rt.hpp"

namespace rt::detail {
// x+y, x-y, y+z, y-z, z+x, z-x. Projections are taken from
// outward-rounded leaf boxes, so even degenerate primitives are enclosed.
struct DiagonalRange { double lo=INFINITY,hi=-INFINITY; };
inline DiagonalRange projectBox(const Small8& n,int j,int k) {
    int a=k/2,b=(a+1)%3;
    if(k&1) return {double(n.lo[a][j])-n.hi[b][j],double(n.hi[a][j])-n.lo[b][j]};
    return {double(n.lo[a][j])+n.lo[b][j],double(n.hi[a][j])+n.hi[b][j]};
}
} // namespace rt::detail
