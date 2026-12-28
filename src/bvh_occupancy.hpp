#pragma once
#include "rt.hpp"

namespace rt::detail {
// A triangle projects to (0,0), (uu,uv), (uv,vv) in the two dot
// products used by the intersection kernel. This works in any orientation.
inline LeafMask makeLeafMask(const LeanLeaf& p) {
    LeafMask m{};
    if(p.shape!=Shape::Triangle) return m;
    double a=dot(p.u,p.u), b=dot(p.u,p.v), c=dot(p.v,p.v);
    double det=a*c-b*b;
    if(!(det>1e-6*a*c && a>1e-24 && c>1e-24 && a<1e24 && c<1e24)) return m;
    double x0=std::min(0.,b), y0=x0;
    double dx=(std::max(a,b)-x0)/8, dy=(std::max(c,b)-y0)/8;
    m.sx=float(1/dx); m.sy=float(1/dy);
    m.tx=float(-x0/dx); m.ty=float(-y0/dy);
    // Mark cells potentially intersecting all three closed half-planes.
    // Pad each side by 0.0001 cell for the float normalization constants.
    // Ill-conditioned triangles above and out-of-grid points below fall back.
    auto radius=[&](double u,double v) {
        return (std::abs(u)*dx+std::abs(v)*dy)*0.5001;
    };
    double ru=radius(c,-b),rv=radius(-b,a),rs=radius(c-b,a-b);
    m.bits=0;
    for(int j=0;j<8;++j) for(int i=0;i<8;++i) {
        double x=x0+(i+.5)*dx,y=y0+(j+.5)*dy;
        double u=x*c-y*b,v=y*a-x*b;
        if(u>=-ru && v>=-rv && u+v<=det+rs)
            m.bits|=uint64_t(1)<<(8*j+i);
    }
    return m;
}

inline bool emptyCell(const LeafMask& m,double wu,double wv) {
    double x=wu*m.sx+m.tx,y=wv*m.sy+m.ty;
    if(!(x>=0 && y>=0 && x<8 && y<8)) return false;
    return !(m.bits & (uint64_t(1)<<(unsigned(x)+8*unsigned(y))));
}
} // namespace rt::detail
