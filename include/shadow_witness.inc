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
#ifdef RT_SRDH
// Per invocation only. A different blocker reduces confidence, while a
// successful segment retest reinforces the current majority candidate.
#ifdef GL_core_profile
uint hotFace=0xffffffffu, hotVotes=0u;
#else
static uint hotFace=0xffffffffu, hotVotes=0u;
#endif
#ifdef RT_DUAL_FACE
#ifdef GL_core_profile
uint secondFace=0xffffffffu;
#else
static uint secondFace=0xffffffffu;
#endif
#endif
void observeFace(uint faceId) {
#ifdef RT_DUAL_FACE
    // Keep the other committed blocker across majority transitions.
    if(faceId!=hotFace) secondFace=hotVotes<=1u ? hotFace : faceId;
#endif
#if RT_SRDH == 1
    hotFace=faceId;
#else
    if(hotVotes==0u || hotFace==faceId) {
        hotFace=faceId;
        hotVotes=min(4u,hotVotes+1u);
    } else {
        --hotVotes;
        if(hotVotes==0u) {
#ifdef RT_DUAL_FACE
            hotFace=faceId;
            hotVotes=1u;
#else
            hotFace=0xffffffffu;
#endif
        }
    }
#endif
}
#endif
#if defined(RT_PROJECTED_CUTS) || defined(RT_SRDH)
// Homogeneous segment test. T is independent of the endpoint, so all
// accepted endpoints for a fixed origin lie in the same convex shadow.
bool projectedInside(SV3 o, SV3 d, SV3 a, SV3 u, SV3 v) {
    SV3 s=o-a, p=cross(d,v), q=cross(s,u);
    float det=dot(u,p), D=abs(det), side=det<0.0?-1.0:1.0;
    float U=side*dot(s,p), V=side*dot(d,q), T=side*dot(v,q);
    float dd=dot(d,d);
    return dd>0.04 && D*D>1e-6*dot(u,u)*dot(v,v)*dd &&
        U>0.002*D && V>0.002*D && U+V<0.998*D && T>0.001*D && T<0.999*D;
}
#endif
#ifdef RT_PENUMBRA
// Project a single opaque witness over a rectangle, then descend only
// into the child containing the requested sample. A failed leaf is unknown.
// Each oriented edge and the two endpoint constraints are affine in d.
bool coversLightCell(SV3 o,SV3 d,SV3 x,SV3 y,SV3 p,SV3 u,SV3 v) {
    return projectedInside(o,d,p,u,v) && projectedInside(o,d+x,p,u,v)
        && projectedInside(o,d+y,p,u,v) && projectedInside(o,d+x+y,p,u,v);
}
bool coversLightSample(SV3 o,SV3 d,SV3 x,SV3 y,float a,float b,SV3 p,SV3 u,SV3 v) {
    if(coversLightCell(o,d,x,y,p,u,v)) return true;
    for(uint level=0u;level<2u;level++) {
        x*=0.5; y*=0.5;
        a*=2.0; b*=2.0;
        if(a>=1.0) { d+=x; a-=1.0; }
        if(b>=1.0) { d+=y; b-=1.0; }
        if(coversLightCell(o,d,x,y,p,u,v)) return true;
    }
    return false;
}
#endif
bool blocksSegment(SV3 origin, SV3 dir, float lengthToLight, SV3 a, SV3 u, SV3 v) {
#ifdef RT_DISTANCE_WITNESS
    // Triangle AABB lower bound against the segment enclosing sphere.
    // A rejected witness still takes the ordinary hardware visibility path.
    SV3 halfRay = dir * (0.5 * lengthToLight);
    SV3 center = (origin - a) + halfRay;
    SV3 zero3 = SV3(0.0,0.0,0.0);
    SV3 gap = max(zero3,max(min(zero3,min(u,v))-center,center-max(zero3,max(u,v))));
    float radius2 = dot(halfRay,halfRay);
    if (dot(gap,gap) > radius2 * 1.0001 + 1e-8) return false;
#endif
#if defined(RT_PROJECTED_CUTS) || defined(RT_SRDH)
    return projectedInside(origin,dir*lengthToLight,a,u,v);
#elif defined(RT_DISABLE_SHADOW_WITNESS)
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
#ifdef RT_SCREEN_DEPTH
// Sparse octahedral light-space map. Collisions are harmless only
// because the stored primitive must block the exact current segment.
uint shadowCell(SV3 v,uint light,uint pixels) {
    v=v/(abs(v.x)+abs(v.y)+abs(v.z));
    float x=v.z>=0 ? v.x : (1-abs(v.y))*(v.x<0 ? -1 : 1);
    float y=v.z>=0 ? v.y : (1-abs(v.x))*(v.y<0 ? -1 : 1);
    uint key=uint((x+1)*63.5)+128u*uint((y+1)*63.5);
    return (key^(light*2654435761u))%min(pixels,65536u);
}
uint mapDepth(float dist) {
    return uint(max(0.0,min(254.0,128.0+12.0*log2(max(dist,1e-6f)))))<<24u;
}
// One producer per coarse tile on the second pass, once the
// first-pass depths are immutable. Readers start on pass three.
SV3 reduceDepthTile(uint tile,uint w,uint h) {
    uint cols=(w+3u)/4u;
    uint left=(tile%cols)*4u, top=(tile/cols)*4u;
    float lo=1e30, hi=0;
    for(uint k=0u;k<16u;++k) {
        uint p=min(top+k/4u,h-1u)*w+min(left+k%4u,w-1u);
        float z=screenDepth(p,w);
        lo=min(lo,z); hi=max(hi,z);
    }
    return SV3(lo,hi,0);
}
// Refine only visited cells, then descend to
// the projected texel. A crossing is a search bound, never proof.
float reflectionLimit(SV3 origin, SV3 dir, SV3 f, SV3 r, SV3 upAxis,
                      float scale, uint w, uint h, bool wide) {
    float t=max(0.001,length(origin)*0.025);
    for(uint stepId=0u;stepId<6u;++stepId) {
        SV3 v=origin+t*dir;
        uint i=priorPixel(v,f,r,upAxis,scale,w,h);
        if(i==0xffffffffu) break;
        // Optional 4x4 -> 2x2 -> texel descent. Clamp partial edge cells.
        if(wide) {
            uint tile=((i/w)/4u)*((w+3u)/4u)+(i%w)/4u;
#ifdef RT_DEPTH_TILES
            SV3 bounds=depthTile(tile,w,h);
#else
            SV3 bounds=reduceDepthTile(tile,w,h);
#endif
            if(length(v)<bounds.x || length(v)>bounds.y+0.45*t) { t*=2.0; continue; }
        }
        uint x=(i%w)&~1u, y=(i/w)&~1u;
        uint j=y*w+x, dx=min(1u,w-1u-x), dy=min(1u,h-1u-y)*w;
        float a=screenDepth(j,w), b=screenDepth(j+dx,w);
        float c=screenDepth(j+dy,w), d=screenDepth(j+dy+dx,w);
        float nearZ=min(min(a,b),min(c,d)), farZ=max(max(a,b),max(c,d));
        float z=length(v);
        if(z>=nearZ && z<=farZ+0.45*t) {
            float gap=z-screenDepth(i,w);
            if(gap>=0.0 && gap<0.45*t) return t*1.01;
        }
        t*=2.0;
    }
    return 1.0e30;
}
#endif
#undef SV3
