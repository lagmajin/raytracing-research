// Re-test the current finite segment against a previously committed opaque
// blocker. Reject ambiguous barycentrics, grazing hits and both endpoints.
// A miss here always falls through to hardware, never certifies visibility.
// Readers only access the opposite checkerboard color. Pass zero seeds
// all pixels without reading. Later writers own their original pixel.
bool witnessWriter(uint x,uint y,uint passId) {
    return passId==0u || ((x^y^passId)&1u)==0u;
}
uint witnessSource(uint x,uint y,uint width,uint height,uint passId) {
#ifdef RT_LOCAL_WITNESS_ONLY
    return 0xffffffffu;
#else
    if(passId==0u) return 0xffffffffu;
    if(!witnessWriter(x,y,passId)) return y*width+x;
    if((passId&2u)!=0u && (y^1u)<height) return (y^1u)*width+x;
    if((x^1u)<width) return y*width+(x^1u);
    return 0xffffffffu;
#endif
}
#ifdef GL_core_profile
#define SV3 vec3
#else
#define SV3 float3
#endif
bool blocksSegment(SV3 origin, SV3 dir, float lengthToLight, SV3 a, SV3 u, SV3 v) {
#ifdef RT_DISABLE_SHADOW_WITNESS
    return false;
#else
    SV3 p=cross(dir,v), s=origin-a, q=cross(s,u);
    float det=dot(u,p);
    if(det*det<=1e-6*dot(u,u)*dot(v,v)) return false;
    SV3 hit=SV3(dot(s,p),dot(dir,q),dot(v,q))/det;
    float guard=max(0.0001,0.0001*lengthToLight);
    return hit.x>0.002 && hit.y>0.002 && hit.x+hit.y<0.998 &&
           hit.z>guard && hit.z<lengthToLight-guard;
#endif
}
// Project a current world hit into a previous pinhole camera. Eye-space
// range, not axial depth, matches the stored primary ray distance.
uint priorPixel(SV3 delta, SV3 f, SV3 r, SV3 upAxis, float scale, uint w, uint h) {
    float z=dot(delta,f);
    if(!(z>0.0)) return 0xffffffffu;
    float pixels=0.5*float(w)/(scale*z);
    float x=0.5*float(w)+pixels*dot(delta,r);
    float y=0.5*float(h)-pixels*dot(delta,upAxis);
    if(!(x>=0.0 && y>=0.0 && x<float(w) && y<float(h))) return 0xffffffffu;
    return uint(y)*w+uint(x);
}
#undef SV3
