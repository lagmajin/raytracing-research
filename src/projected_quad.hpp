#pragma once
#include "rt.hpp"

namespace rt::detail {
// Projected solid angle of a parallelogram. Each great-circle
// edge contributes half its signed angle times its unit plane normal.
inline double quadMass(Vec p, Vec u, Vec v, Vec n, bool clip=false) {
    auto edge=[&](Vec a,Vec b) {
        Vec w=cross(a,b);
        double r=length(w);
        return r>0 ? dot(w,n)*(std::atan2(r,dot(a,b))/r) : 0.;
    };
    Vec b=p+u,c=b+v,d=p+v;
    if(!clip) return .5*std::abs(edge(p,b)+edge(b,c)+edge(c,d)+edge(d,p));
    // One half-space cuts a convex quad into at most five vertices.
    // Retain the new horizon edge in the projected area integral.
    Vec vertices[8]; // allow a crossing per edge even under roundoff
    int count=0;
    Vec a=d;
    double ha=dot(a,n);
    for(Vec z : {p,b,c,d}) {
        double hz=dot(z,n);
        if((ha>0 && hz<0) || (ha<0 && hz>0))
            vertices[count++]=a+(z-a)*(ha/(ha-hz));
        if(hz>=0) vertices[count++]=z;
        a=z;
        ha=hz;
    }
    if(count<3) return 0;
    double sum=0;
    for(int i=0;i<count;++i) sum+=edge(vertices[i],vertices[(i+1)%count]);
    return .5*std::abs(sum);
}

// Return density relative to uniform area. Sample and reverse MIS evaluation
// use the very same conditional splits, including rounding and probability floors.
template<bool sample>
inline double projectedQuad(const Primitive& light,Vec from,Vec n,double& x,double& y,Vec hit={},bool horizon=false) {
    if(light.shape!=Shape::Quad) return 1;
    Vec p=light.p-from,u=light.u,v=light.v;
    double uu=dot(u,u),uv=dot(u,v),vv=dot(v,v),det=uu*vv-uv*uv;
    bool clip=dot(p,n)+std::min(0.,dot(u,n))+std::min(0.,dot(v,n))<=1e-7;
    if(!(det>1e-8*uu*vv && (!clip || horizon) &&
         dot(cross(u,v),-p)>1e-7*std::sqrt(det))) return 1;
    double mass=quadMass(p,u,v,n,clip);
    if(!(mass>1e-8 && mass<=pi+1e-8)) return 1;
    if constexpr(!sample) {
        Vec d=hit-light.p;
        double du=dot(d,u),dv=dot(d,v);
        x=(du*vv-dv*uv)/det;
        y=(dv*uu-du*uv)/det;
    }
    double density=1, start[2]={}, span[2]={1,1};
    for(int i=0;i<4;++i) {
        int a=i&1;
        double& r=a ? y : x;
        Vec& axis=a ? v : u;
        axis=axis*.5;
        span[a]*=.5;
        double left=quadMass(p,u,v,n,clip);
        double q=mass>1e-12 ? std::clamp(left/mass,.025,.975) : .5;
        bool high=sample ? r>=q : r>=start[a]+span[a];
        double prob=high ? 1-q : q;
        density*=2*prob;
        if constexpr(sample) r=(r-(high?q:0.))/prob;
        if(high) {
            p=p+axis;
            start[a]+=span[a];
        }
        mass=high ? std::max(0.,mass-left) : left;
    }
    if constexpr(sample) {
        x=start[0]+span[0]*x;
        y=start[1]+span[1]*y;
    }
    return density;
}
} // namespace rt::detail
