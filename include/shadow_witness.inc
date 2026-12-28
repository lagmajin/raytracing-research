// Re-test the current finite segment against a previously committed opaque
// blocker. Reject ambiguous barycentrics, grazing hits and both endpoints.
// A miss here always falls through to hardware, never certifies visibility.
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
#undef SV3
