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
// Project all three vertices before bounding. Fall back to the padded box
// for ill-conditioned faces and non-triangles. Keep a scale-dependent guard
// for cancellation when the signed diagonal is small in world coordinates.
inline DiagonalRange projectTriangle(const LeanLeaf& p,int k,DiagonalRange box) {
    if(p.shape!=Shape::Triangle) return box;
    double a=dot(p.u,p.u), b=dot(p.u,p.v), c=dot(p.v,p.v);
    if(!(a*c-b*b>1e-6*a*c && a>1e-24 && c>1e-24 && a<1e24 && c<1e24)) return box;
    int x=k/2,y=(x+1)%3;
    auto project=[&](Vec v){return (k&1) ? v[x]-v[y] : v[x]+v[y];};
    double t=project(p.p), u=t+project(p.u), v=t+project(p.v);
    double scale=std::abs(p.p[x])+std::abs(p.p[y])+std::abs(p.u[x])+std::abs(p.u[y])
                +std::abs(p.v[x])+std::abs(p.v[y]);
    double pad=8*std::numeric_limits<float>::epsilon()*std::max(1.0,scale);
    return {std::max(box.lo,std::min({t,u,v})-pad),std::min(box.hi,std::max({t,u,v})+pad)};
}
} // namespace rt::detail
