// Pi times BRDF. Shared by C++, DXC and glslang. Inputs are unit vectors,
// both incident and exit directions point away from the surface.
#ifdef __cplusplus
#define SF double
#define SV Vec
#define SF_UNIT unit
#define SF_INLINE static inline
using std::sqrt;
using std::sin;
using std::cos;
#else
#define SF float
#define SF_UNIT normalize
#define SF_INLINE
#ifdef GL_core_profile
#define SV vec3
#else
#define SV float3
#endif
#endif
SF_INLINE SF sfClamp(SF x) { return x<0 ? 0 : (x>1 ? 1 : x); }
SF_INLINE SF sfSquare(SF x) { return x*x; }
SF_INLINE SF sfFifth(SF x) { return x*x*x*x*x; }
SF_INLINE SV sfAxis(SV n,SV axis) {
    SV t=axis-n*dot(axis,n);
    if(dot(t,t)<1e-16) {
        t.x=n.z; t.y=0; t.z=-n.x;
        if(dot(t,t)<1e-8) { t.x=0; t.y=-n.z; t.z=n.y; }
    }
    return SF_UNIT(t);
}
// Band-limit a pair of crossed yarn slopes using the UV footprint.
SF_INLINE SV sfClothNormal(SV n,SV t,SF u,SF v,SF footprint) {
    SF gain=.135*sfSquare(sfClamp(1-96*footprint));
    SF a=603.185789*u, b=603.185789*v;
    return SF_UNIT(n+gain*(t*(cos(a)*sin(b))+cross(n,t)*(sin(a)*cos(b))));
}
// Charlie distribution (inverse roughness 2), Neubelt visibility.
// The reciprocal azimuthal factor favors directions across the yarn.
SF_INLINE SF sfSheen(SV n,SV t,SV v,SV l) {
    SF nv=sfClamp(dot(n,v)), nl=sfClamp(dot(n,l));
    if(nv<=0 || nl<=0) return 0;
    SV h=SF_UNIT(v+l);
    SF across=1-sfSquare(dot(h,t));
    return .38*(1-sfSquare(sfClamp(dot(n,h))))*(.35+.65*across)/(nv+nl-nv*nl+.02);
}
SF_INLINE SF sfSmith(SV w,SV t,SV b,SF nw,SF ax,SF ay) {
    return nw+sqrt(nw*nw+sfSquare(ax*dot(w,t))+sfSquare(ay*dot(w,b)));
}
SF_INLINE SF sfGgx(SV n,SV t,SV v,SV l,SV h,SF ax,SF ay) {
    SV b=cross(n,t);
    SF q=sfSquare(dot(h,t)/ax)+sfSquare(dot(h,b)/ay)+sfSquare(dot(h,n));
    return 1/(ax*ay*q*q*sfSmith(v,t,b,dot(n,v),ax,ay)*sfSmith(l,t,b,dot(n,l),ax,ay));
}
SF_INLINE SF sfPass(SF mu) { return .96*(1-sfFifth(1-sfClamp(mu))); }
SF_INLINE SF sfWoodBase(SV n,SV v,SV l) {
    return sfPass(dot(n,v))*sfPass(dot(n,l))*.965;
}
// Smooth air/varnish interface plus a broader, grain-aligned lower
// interface. Single return approximation, neglecting internal refraction.
SF_INLINE SF sfWoodCoat(SV n,SV t,SV v,SV l,SF alpha) {
    if(dot(n,v)<=0 || dot(n,l)<=0) return 0;
    SV h=SF_UNIT(v+l);
    SF edge=sfFifth(1-sfClamp(dot(v,h)));
    SF outer=(.04+.96*edge)*sfGgx(n,t,v,l,h,.62*alpha,1.18*alpha);
    SF inner=(.018+.982*edge)*sfGgx(n,t,v,l,h,.92*alpha,2.15*alpha);
    return outer+sfPass(dot(n,v))*sfPass(dot(n,l))*inner;
}
#undef SF
#undef SV
#undef SF_UNIT
#undef SF_INLINE
