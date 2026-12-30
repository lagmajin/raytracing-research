// Bilinear density over a parallelogram. Corner order 00,10,01,11.
// A uniform component bounds the reciprocal even at grazing incidence.
#ifdef RT_ROSEN106
#ifdef RT_ROSEN_GLSL
#define R2 vec2
#define R3 vec3
#define R4 vec4
#define BLEND106 mix
#else
#define R2 float2
#define R3 float3
#define R4 float4
#define BLEND106 lerp
#endif
float corner106(R3 d) {
    float inv=1.0/max(dot(d,d),1.e-6);
#if RT_ROSEN106==3
    return inv*inv;
#else
    return inv;
#endif
}
R4 guide106(R3 d,R3 u,R3 v) {
    R4 k=R4(corner106(d),corner106(d+u),corner106(d+v),corner106(d+u+v));
    return k*(3.2/max(k.x+k.y+k.z+k.w,1.e-30))+.2;
}
float invert106(float r,float a,float b) {
    // Rationalized positive root of (b-a)x^2 + 2ax = r(a+b).
    return r*(a+b)/(a+sqrt(max(0.,a*a+r*(b*b-a*a))));
}
float density106(R4 k,R2 uv) {
    R2 h=BLEND106(k.xz,k.yw,uv.x);
#if RT_ROSEN106==1
    return .5*(h.x+h.y);
#else
    return BLEND106(h.x,h.y,uv.y);
#endif
}
float warp106(R4 k,inout R2 uv) {
    uv.x=invert106(uv.x,k.x+k.z,k.y+k.w);
#if RT_ROSEN106!=1
    R2 h=BLEND106(k.xz,k.yw,uv.x);
    uv.y=invert106(uv.y,h.x,h.y);
#endif
    return density106(k,uv);
}
float reverse106(R3 d,R3 u,R3 v,R3 local) {
    R3 n=cross(u,v);
    float det=dot(n,n);
    if(det<=0.) return 1.;
    R2 uv=R2(dot(cross(local,v),n),dot(cross(u,local),n))/det;
    return density106(guide106(d,u,v),clamp(uv,0.,1.));
}
#undef R2
#undef R3
#undef R4
#undef BLEND106
#endif
