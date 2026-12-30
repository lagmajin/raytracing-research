#ifndef RT_FORMULA
#define RT_FORMULA 0
#endif
// DXR 1.1 inline ray tracing, Shader Model 6.5.
#ifdef RT_LANE_ORDER
#include "../include/lane_order_130.inc"
#endif
struct Material { float3 color; uint kind; float ior, alpha, invLoss; uint reduced; float4 lo, hi; float2 uvScale,uvOffset; uint textureLayer; uint spectralColumn; uint2 texturePad; };
// pad0 bit 31 tags exact-black emitters; light-tree/index readers mask it.
struct Quad { float3 p; uint material; float3 u; uint pad0; float3 v; uint pad1; float2 uv0,uvU,uvV; float3 n0,nU,nV; };
struct Sphere { float3 p; float radius; uint material; uint3 pad; };
RaytracingAccelerationStructure world : register(t0);
StructuredBuffer<Material> materials : register(t1);
StructuredBuffer<Quad> quads : register(t2);
StructuredBuffer<Sphere> spheres : register(t3);
StructuredBuffer<uint> lights : register(t4);
// Four header floats (environment RGB, texture flag), then photometry samples.
StructuredBuffer<float> photometryProfile : register(t9);
#ifdef RT_LIGHT_LINK
// Word-major [64-bit group word][DXR primitive]. The first word's lightBit
// holds group index + 1 (zero means unrestricted) and primitive count.
struct LinkRecord { uint2 receiveMask; uint2 shadowMask; uint2 lightBit; };
// t5 is shared with medium/spectral buffers; those modes are incompatible.
StructuredBuffer<LinkRecord> linkRecords : register(t5);
uint linkRecordIndex(uint primitive) {
    return (primitive&0x80000000u)!=0 ? spheres[primitive&0x7fffffffu].pad.x : primitive;
}
bool receivesLight(uint lightQuad,uint primitive) {
    uint2 light=linkRecords[lightQuad].lightBit;
    if(light.x==0) return true;
    uint group=light.x-1;
    uint2 mask=linkRecords[(group>>6)*light.y+linkRecordIndex(primitive)].receiveMask;
    return (mask[(group>>5)&1] & (1u<<(group&31)))!=0;
}
bool castsLinkedShadow(uint recordIndex,uint2 light) {
    if(light.x==0) return true;
    uint group=light.x-1;
    uint2 mask=linkRecords[(group>>6)*light.y+recordIndex].shadowMask;
    return (mask[(group>>5)&1] & (1u<<(group&31)))!=0;
}
#endif
#ifdef RT_WAVEFRONT_PRIMARY
struct WavefrontRay { float4 originMin; float4 directionMax; };
RWStructuredBuffer<WavefrontRay> wavefrontRays : register(u2);
#ifdef RT_WAVEFRONT_COMPACT
RWStructuredBuffer<uint> wavefrontQueue : register(u3);
RWByteAddressBuffer wavefrontDispatchArgs : register(u4);
#endif
#endif
#if defined(RT_ALPHA_CUTOUT) && !defined(RT_CHECKER)
Texture2D<float4> checkerTexture : register(t6);
SamplerState checkerSampler : register(s0);
#elif defined(RT_CHECKER)
Texture2DArray<float4> checkerTexture : register(t6);
Texture2D<float4> normalTexture : register(t7);
Texture2D<float4> environmentTexture : register(t8);
#ifdef RT_ALPHA_CUTOUT
Texture2D<float4> alphaTexture : register(t10);
#endif
SamplerState checkerSampler : register(s0);
#endif
RWStructuredBuffer<float4> outputImage : register(u0);
RWStructuredBuffer<uint> counters : register(u1);
#ifdef RT_RIS_SPATIAL
struct SpatialRecord {
    float4 pointValid;
    float4 normalTarget;
    float4 albedoSum;
    float4 samplePoint;
    uint4 ids;
    float4 direct;
};
RWStructuredBuffer<SpatialRecord> spatialRecords : register(u2);
RWStructuredBuffer<SpatialRecord> historyRecords : register(u3);
#endif
cbuffer Params : register(b0) {
    float4 eye; // w selects the closest-approach sphere intersection.
    float4 forward;
    float4 right;
    float4 up;
    uint4 dimensions; // width, height, samples, depth
    float4 lens;      // tan(horizontal FOV/2), width/height, direct bound
    uint4 control;    // seed, roulette depth, flags, light count
    float4 intensity;
    uint4 groups;
    uint4 temporal; // frame, active rank, historical path count, reserved
};
#ifdef RT_SPECTRAL
#include "spectral.hlsli"
#endif
#include "stochastic_texture_index.hlsli"
// Dedicated interactive beauty dispatch, 2 spp, no temporal history.
#ifdef RT_MOTION_SINGLE
#define temporal uint4(0,0,0,0)
#define dimensions uint4(dimensions.xy,2u,dimensions.w)
#endif
#ifdef RT_ROOM_STILL
#define temporal uint4(0,0,0,0)
#define groups uint4(0,0,0,0)
#define intensity float4(0,-1,0,0)
#endif
#ifdef RT_ROOM_PROFILE
// Host checks the fixed beauty dispatch before selecting this binary.
#define dimensions uint4(dimensions.xy,1u,3u)
#define control uint4(control.x,0u,0u,control.w)
#define lens float4(lens.xy,0,0)
#endif
#ifdef RT_SCENE_UNIFORM
// Uniform emitter and default camera/path sampling. Keep dispatch bits.
#define control uint4(control.xy,control.z & 0xc79u,control.w)
#elif defined(RT_NO_STATS)
// Preserve transport options while making counter collection and wave reduction unreachable.
#define control uint4(control.xy,control.z & ~6u,control.w)
#endif
#ifdef RT_FAST_SURFACE
// One surface-only variant: no instrumentation, history or shadow thinning.
#define control uint4(control.xy,control.z & (128u|256u|512u|4096u|8192u|16384u|32768u|65536u|131072u|262144u|524288u|1048576u|2097152u|4194304u|8388608u|16777216u|33554432u|67108864u|0xf8000000u),control.w)
#define lens float4(lens.xy,0,0)
#define temporal uint4(0,0,0,0)
#endif
static const float PI = 3.14159265358979323846;
float photometricScale(Quad q,float3 outgoing) {
#ifdef RT_SCENE_PLAIN
    return 1;
#endif
    uint encodedOffset=materials[q.material].reduced;
    if(encodedOffset==0) return 1;
    float3 normal=normalize(cross(q.u,q.v));
    float cosine=dot(normal,outgoing);
    if(cosine<=0) return 0;
    float3 axis0=normalize(q.u-normal*dot(q.u,normal));
    float3 axis90=q.v-normal*dot(q.v,normal);
    axis90=normalize(axis90-axis0*dot(axis90,axis0));
    float gamma=acos(saturate(cosine))*(180.0/PI);
    float c=atan2(dot(outgoing,axis90),dot(outgoing,axis0))*(180.0/PI);
    c=c<0 ? c+360.0 : c;
    uint c0=((uint)floor(c))%360, c1=(c0+1)%360;
    uint g0=min((uint)floor(gamma),89u), g1=g0+1;
    float tc=c-floor(c), tg=gamma-g0;
    uint offset=(encodedOffset+3)+(c0*91+g0);
    float a=lerp(photometryProfile[offset],photometryProfile[offset+1],tg);
    offset=(encodedOffset+3)+(c1*91+g0);
    float b=lerp(photometryProfile[offset],photometryProfile[offset+1],tg);
    return lerp(a,b,tc);
}
float paneFresnel(float mu) { return .04+.96*pow(1-saturate(mu),5); }
float3 emitterRadiance(Quad q,float3 outgoing) {
    Material emitter=materials[q.material];
#ifdef RT_ROOM_STILL
    return emitter.color;
#endif
#ifdef RT_CHECKER
    if(emitter.texturePad.y==7 || emitter.texturePad.y==10) {
        float u=.5+atan2(outgoing.x,outgoing.z)/(2*PI);
        float v=.5+asin(clamp(outgoing.y,-1.,1.))/PI;
        float f=emitter.texturePad.y==10 ? paneFresnel(dot(normalize(cross(q.u,q.v)),outgoing)) : 0;
        return emitter.color*((1-f)/(1+f))*checkerTexture.SampleLevel(checkerSampler,
            float3(u,clamp(v,.001,.999),emitter.textureLayer),0).rgb;
    }
#endif
    if(emitter.texturePad.y==5) {
        float t=saturate(.5-2.4*outgoing.y);
        return emitter.color*lerp(float3(1,.91,.78),float3(.48,.68,1),t)*(.36+.64*t);
    }
    return emitter.color*photometricScale(q,outgoing);
}
float3 environmentRadiance(float3 direction) {
#if defined(RT_CHECKER) && !defined(RT_SCENE_PLAIN) && !defined(RT_ROOM_STILL)
    if(photometryProfile[3]>0) {
        uint width,height; environmentTexture.GetDimensions(width,height);
        float u=.5+atan2(direction.z,direction.x)/(2*PI);
        float v=acos(clamp(direction.y,-1,1))/PI;
        float2 p=float2(u*width,v*height)-.5;
        int2 base=int2(floor(p));
        int w=int(width),h=int(height);
        // u is in [0,1], so the bilinear base is in [-1,w-1].
        int x0=base.x<0 ? w-1 : base.x;
        int x1=x0+1; x1=x1>=w ? 0 : x1;
        // v is in [0,1], so only one side of each clamp can be reached.
        int y0=max(base.y,0),y1=min(base.y+1,h-1);
        float2 f=frac(p);
        float3 a=lerp(environmentTexture.Load(int3(x0,y0,0)).rgb,environmentTexture.Load(int3(x1,y0,0)).rgb,f.x);
        float3 b=lerp(environmentTexture.Load(int3(x0,y1,0)).rgb,environmentTexture.Load(int3(x1,y1,0)).rgb,f.x);
        return lerp(a,b,f.y);
    }
#endif
    return float3(photometryProfile[0],photometryProfile[1],photometryProfile[2]);
}
uint hash(uint x) {
    x ^= x >> 16; x *= 0x7feb352du; x ^= x >> 15;
    x *= 0x846ca68bu; return x ^ (x >> 16);
}
#define RR_HASH hash
#include "../include/paired_rr.inc"
#define LOD3 float3
#define LOD4 float4
#define LOD_READ(i) outputImage[2073600u+(i)]
#define LOD_WRITE(i,v) outputImage[2073600u+(i)]=(v)
#define LOD_ARGS(i,n) LOD_WRITE(i,asfloat(uint4(n,1u,1u,0u)))
#define LOD_PIXEL(i) outputImage[i]
#include "../include/lod_error.inc"
float random(inout uint state) {
    state = hash(state + 0x9e3779b9u);
    return (float(state >> 8) + 0.5) * (1.0 / 16777216.0);
}
#if defined(RT_STOCHASTIC_ALBEDO) || defined(RT_CLAS_STF)
#include "stochastic_albedo.hlsli"
#endif
#ifdef RT_STOCHASTIC_NORMAL
#include "stochastic_normal.hlsli"
#endif
float3 offsetPoint(float3 p, float3 n, float3 d) {
    float scale = 1e-5 * max(1.0, max(abs(p.x), max(abs(p.y), abs(p.z))));
    return p + n * (dot(n,d) >= 0 ? scale : -scale);
}
float sphereHit(float3 o, float3 d, Sphere s, float lo, float hi) {
    float3 oc = o-s.p;
    float a=dot(d,d), b=dot(oc,d), c=dot(oc,oc)-s.radius*s.radius;
    // Avoid the difference of two distance-squared terms when r << |oc|.
    // Keep the original quadratic as a separate control for close / inside rays.
    if(eye.w!=0) {
        if(!(a>0)) return -1;
        precise float mid=-b/a;
        precise float3 radial=mad(mid,d,oc);
        precise float h2=s.radius*s.radius-dot(radial,radial);
        if(!(h2>=0)) return -1;
        float dt=sqrt(h2/a);
        float nearT=mid-dt;
        float pick=nearT>=lo ? nearT : mid+dt;
        return pick>=lo && pick<=hi ? pick : -1;
    }
    float disc=b*b-a*c;
    if(disc<0 || a==0) return -1;
    float root=sqrt(disc);
    float q=-b-(b>=0 ? root : -root);
    float t0=q==0 ? -b/a : q/a, t1=q==0 ? t0 : c/q;
    if(t0>t1) { float tmp=t0; t0=t1; t1=tmp; }
    float t=t0>=lo ? t0 : t1;
    return t>=lo && t<=hi ? t : -1;
}
struct Hit { float t; float3 n; float2 uv; uint material; uint quadIndex; uint primitive; uint instance; bool found;
#ifdef RT_ROOM_CONNECTIONS
    uint blocked;
#endif
#ifdef RT_CHECKER
    float curvature;
#endif
};
struct PathGuide { float3 normal; float viewZ; float roughness; uint kind; uint primitive; uint material; float diffuseHitDistance; float specularHitDistance; };
// Preserve the two virtual slots used by face attributes and UV decoding.
// ID 0 is a fully paired BLAS. IDs 2+ encode the number of paired quads.
// After the paired prefix every real triangle occupies an even virtual slot.
uint faceSlot(uint instanceId, uint primitive) {
    if(instanceId<2) return primitive;
    uint firstSingle=2*(instanceId-2);
    return primitive+(primitive-min(primitive,firstSingle));
}
#define RT_SCREEN_DEPTH
#define RT_DEPTH_TILES
uint tileBase(uint w,uint h) { return ((control.y&0x10000u)!=0 ? 9u : 8u)*w*h; }
float3 depthTile(uint tile,uint w,uint h) { return outputImage[tileBase(w,h)+tile].xyz; }
float screenDepth(uint i,uint w) {
    return outputImage[7u*w*dimensions.y+i].x;
}
#ifdef RT_CAST
#include "../include/moving_caster.inc"
#endif
#include "../include/shadow_witness.inc"
#if !defined(RT_ALPHA_CUTOUT) && !defined(RT_OMM) && !defined(RT_LIGHT_LINK) && !defined(RT_CLUSTERED)
#define RT_OPAQUE_WITNESS
static uint primaryBlocker=0xffffffffu, backupBlocker=0xffffffffu;
bool useOpaqueWitness() {
#ifdef RT_NO_WITNESS99
    return false;
#endif
#if defined(RT_PROJECTED_CUTS) || defined(RT_DISTANCE_WITNESS) || defined(RT_FORCE_WITNESS)
    return true;
#else
    return (control.y&0x00400000u)!=0;
#endif
}
bool cachedShadow(uint index,float3 origin,float3 dir,float dist) {
    Quad blocker=quads[index];
    return blocksSegment(origin,dir,dist,blocker.p,blocker.u,blocker.v);
}
#endif
#ifdef RT_ROOM_BEAM
bool beamHit(float3 o,float3 d,uint index,out Hit h) {
    h=(Hit)0;
    uint x=index%dimensions.x,y=index/dimensions.x;
    uint base=control.w+10*((y/16)*(dimensions.x/16)+x/16);
    uint i=lights[base];
    if(i==0xffffffffu) return false;
    float3 a=asfloat(uint3(lights[base+1],lights[base+2],lights[base+3]));
    float3 u=asfloat(uint3(lights[base+4],lights[base+5],lights[base+6]))-a;
    float3 v=asfloat(uint3(lights[base+7],lights[base+8],lights[base+9]))-a;
    float3 p=cross(d,v),q=cross(o-a,u);
    float det=dot(u,p);
    if(abs(det)<1e-10) return false;
    float2 b=float2(dot(o-a,p),dot(d,q))/det;
    h.t=dot(v,q)/det;
    if(!(min(b.x,b.y)>1e-5 && b.x+b.y<.99999 && h.t>1e-6)) return false;
    Quad face=quads[i/2];
    if(i%2==1) b=float2(b.x+b.y,1-b.x);
    h.uv=face.uv0+b.x*face.uvU+b.y*face.uvV;
    h.n=normalize(face.n0+b.x*face.nU+b.y*face.nV);
    if(dot(h.n,normalize(cross(face.u,face.v)))<0) h.n=-h.n;
    h.material=face.material;
#ifdef RT_BEAM_AUDIT
    h.instance=i;
#endif
    h.primitive=h.quadIndex=i/2;
    h.found=true;
    return true;
}
#endif
#ifdef RT_ROOM_CONNECTIONS
float3 connectionVector(uint i) {
    return asfloat(uint3(lights[i],lights[i+1],lights[i+2]));
}
bool reachesEmitter(float3 o,float3 d) {
    // Black environment and finite lights only. Treat parallel axes as
    // unconstrained, never divide zero or reject an uncertain grazing ray.
    bool3 parallel=abs(d)<1e-7;
    float3 inv=rcp(select(parallel,float3(1,1,1),d));
    for(uint i=0;i<control.w;++i) {
        uint k=control.w+12*i;
        float3 a=(connectionVector(k)-o)*inv,b=(connectionVector(k+3)-o)*inv;
        float3 lo=select(parallel,float3(-1e30,-1e30,-1e30),min(a,b));
        float3 hi=select(parallel,float3(1e30,1e30,1e30),max(a,b));
        if(max(max(lo.x,lo.y),max(lo.z,0.))<=min(hi.x,min(hi.y,hi.z))+.0001) return true;
    }
    return false;
}
bool crossesShade(uint i,float3 origin,float3 endpoint) {
    uint k=control.w+12*i+6;
    float3 lo=connectionVector(k),hi=connectionVector(k+3);
    if(!all(endpoint>lo+.0002) || !all(endpoint<hi-.0002) || origin.y>=lo.y-.001) return false;
    float down=endpoint.y-lo.y,up=lo.y-origin.y;
    float2 low=lo.xz-.0005,high=hi.xz+.0005;
    return any((low-origin.xz)*down>(endpoint.xz-low)*up) ||
           any((origin.xz-high)*down>(high-endpoint.xz)*up);
}
#endif
Hit intersectLinked(float3 o, float3 d, float lo, float hi, bool shadow,uint2 lightBit) {
    RayDesc ray;
    ray.Origin=o; ray.Direction=d; ray.TMin=lo; ray.TMax=hi;
#ifdef RT_OMM
    RayQuery<RAY_FLAG_NONE, RAYQUERY_FLAG_ALLOW_OPACITY_MICROMAPS> q;
#elif defined(RT_ALPHA_CUTOUT) || defined(RT_LIGHT_LINK)
    RayQuery<RAY_FLAG_NONE> q;
#elif defined(RT_CLUSTERED)
    // Preview DXC does not yet declare the HLSL constant from the specification.
#ifdef RT_CLAS_TRIANGLES
    RayQuery<RAY_FLAG_FORCE_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES, 0x2> q;
#else
    RayQuery<RAY_FLAG_FORCE_OPAQUE, 0x2> q;
#endif
#else
#ifdef RT_TRIANGLE_QUERY
    RayQuery<RAY_FLAG_FORCE_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> q;
#else
    RayQuery<RAY_FLAG_FORCE_OPAQUE> q;
#endif
#endif
    q.TraceRayInline(world, shadow ? RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH : RAY_FLAG_NONE, 0xff, ray);
#if defined(RT_CLAS_TRIANGLES) || (defined(RT_OPAQUE_ONCE99) && defined(RT_TRIANGLE_QUERY) && defined(RT_OPAQUE_WITNESS))
    // Forced opaque triangles, no procedural candidates or any-hit callbacks.
    q.Proceed();
#else
    while(q.Proceed()) {
#if defined(RT_LIGHT_LINK) || defined(RT_ALPHA_CUTOUT)
        if(q.CandidateType()==CANDIDATE_NON_OPAQUE_TRIANGLE) {
            uint primitive=faceSlot(q.CandidateInstanceID(),q.CandidatePrimitiveIndex()), qi=primitive/2;
            bool accept=true;
#ifdef RT_LIGHT_LINK
            if(shadow && !castsLinkedShadow(qi,lightBit)) accept=false;
#endif
#ifdef RT_ALPHA_CUTOUT
            float2 bary=q.CandidateTriangleBarycentrics();
            float2 coord=primitive%2==0 ? bary : float2(bary.x+bary.y,1-bary.x);
            Quad candidate=quads[qi];
            float2 uv=candidate.uv0+coord.x*candidate.uvU+coord.y*candidate.uvV;
            Material cm=materials[candidate.material]; uv=uv*cm.uvScale+cm.uvOffset;
#ifdef RT_CHECKER
            float alpha=alphaTexture.SampleLevel(checkerSampler,uv,0).r;
#else
            float alpha=checkerTexture.SampleLevel(checkerSampler,uv,0).r;
#endif
            accept=accept && alpha>=.35;
#endif
            if(accept) q.CommitNonOpaqueTriangleHit();
        }
#endif
        if(q.CandidateType()==CANDIDATE_PROCEDURAL_PRIMITIVE) {
            uint i=q.CandidatePrimitiveIndex();
#ifdef RT_LIGHT_LINK
            if(shadow && !castsLinkedShadow(spheres[i].pad.x,lightBit)) continue;
#endif
            float limit=q.CommittedStatus()==COMMITTED_NOTHING ? hi : q.CommittedRayT();
            float t=sphereHit(q.CandidateObjectRayOrigin(),q.CandidateObjectRayDirection(),spheres[i],lo,limit);
            if(t>=0) {
                // Multiple translated instances can produce the same FP32 t.
                // Prefer the lower stable (instance, primitive) pair at a tie.
                if(eye.w!=0 && !shadow && t==limit &&
                   q.CommittedStatus()==COMMITTED_PROCEDURAL_PRIMITIVE_HIT) {
                    uint nextId=q.CandidateInstanceIndex(), oldId=q.CommittedInstanceIndex();
                    if(nextId>oldId || (nextId==oldId && i>=q.CommittedPrimitiveIndex())) continue;
                }
                q.CommitProceduralPrimitiveHit(t);
            }
        }
    }
#endif
    Hit h=(Hit)0;
    h.found=q.CommittedStatus()!=COMMITTED_NOTHING;
#ifdef RT_OPAQUE_WITNESS
    if(shadow && h.found && useOpaqueWitness()) {
        h.t=q.CommittedRayT();
        h.quadIndex=0xffffffffu;
        if(q.CommittedStatus()==COMMITTED_TRIANGLE_HIT && q.CommittedInstanceID()!=1)
            h.quadIndex=faceSlot(q.CommittedInstanceID(),q.CommittedPrimitiveIndex())/2;
    }
#endif
#ifdef RT_SRDH
    if(shadow && h.found && q.CommittedStatus()==COMMITTED_TRIANGLE_HIT && q.CommittedInstanceID()!=1)
        observeFace(q.CommittedGeometryIndex());
#endif
    if(!h.found || shadow) return h;
    h.t=q.CommittedRayT();
    h.instance=q.CommittedInstanceIndex();
    uint i=q.CommittedPrimitiveIndex();
    if(q.CommittedInstanceID()!=1) {
#ifdef RT_CLUSTERED
        uint qi=q.CommittedGeometryIndex();
#else
        i=faceSlot(q.CommittedInstanceID(),i);
        uint qi=i/2;
#ifdef RT_BEAM_AUDIT
        h.instance=i;
#endif
#endif
        Quad quad=quads[qi];
#ifdef RT_ROOM_CONNECTIONS
        h.blocked=quad.pad0&65535u;
#endif
#ifdef RT_OBJECT_POSITIONS
        BuiltInTrianglePositions pos=q.CommittedTriangleObjectPositions();
        float3 geometric=normalize(cross(pos.p1-pos.p0,pos.p2-pos.p0));
#else
        float3 geometric=normalize(cross(quad.u,quad.v));
#endif
        h.material=quad.material; h.quadIndex=qi;
        float2 bary=q.CommittedTriangleBarycentrics();
        float2 uvCoord=bary;
        if(i%2==1) uvCoord=float2(bary.x+bary.y,1-bary.x);
#ifdef RT_KITCHEN_UV
        // Kitchen motion experiment only: layer zero is white and there
        // are no UV-driven finish, normal, diagnostic or opacity paths.
        h.uv=0;
        [branch] if(materials[h.material].textureLayer!=0)
#endif
        h.uv=quad.uv0+uvCoord.x*quad.uvU+uvCoord.y*quad.uvV;
        h.n=normalize(quad.n0+uvCoord.x*quad.nU+uvCoord.y*quad.nV);
        if(dot(h.n,geometric)<0) h.n=-h.n;
        h.primitive=qi;
    } else {
        Sphere s=spheres[i];
        float3 origin=q.CommittedObjectRayOrigin(), direction=q.CommittedObjectRayDirection();
        h.n=(origin+direction*h.t-s.p)/s.radius;
        if(eye.w!=0) {
            precise float3 n=mad(h.t,direction,origin-s.p);
            h.n=dot(n,n)>0 ? normalize(n) : -normalize(direction);
        }
        h.material=s.material; h.quadIndex=0xffffffffu;
        h.uv=float2(atan2(h.n.z,h.n.x)/(2*PI)+.5,asin(clamp(h.n.y,-1,1))/PI+.5);
        h.primitive=0x80000000u|i;
#ifdef RT_CHECKER
        h.curvature=1/max(s.radius,1e-6);
#endif
    }
    return h;
}
#ifdef RT_RAY_PACK
// Involutive exchange. Only exchange with a live lane to keep divergent
// paths safe. The low half gets smaller direction octants.
uint packetPeer(float3 v) {
    uint lane=WaveGetLaneIndex(),peer=lane^(WaveGetLaneCount()/2);
    uint4 mask=WaveActiveBallot(true);
    if((mask[peer>>5]&(1u<<(peer&31)))==0) peer=lane;
    uint key=(uint(v.z<0)<<2)|(uint(v.y<0)<<1)|uint(v.x<0);
    uint other=WaveReadLaneAt(key,peer);
    return (lane<peer ? key>other : key<other) ? peer : lane;
}
#endif

Hit intersect(float3 o,float3 d,float lo,float hi,bool shadow) {
    return intersectLinked(o,d,lo,hi,shadow,uint2(0,0));
}
#ifdef RT_DAG
#include "auto_transport.hlsli"
#define DIRECT_TERM(pl,pb,w) (cs/PI*safeMIS(pl,pb,w))
#elif RT_FORMULA & 2
#define DIRECT_TERM(pl,pb,w) (cs/(PI*((pl)+(pb)*((pb)/(pl)))))
#else
#define DIRECT_TERM(pl,pb,w) (cs/(PI*(pl)))*(w)
#endif
float powerWeight(float a,float b) {
    if(a==0) return 0;
#if RT_FORMULA & 32
    if(a>=b) {
        float r=b/a; return 1/(1+r*r);
    }
    float r=a/b; return r*r/(1+r*r);
#else
    float r=b/a; return 1/(1+r*r);
#endif
}
#include "../include/area_mis_130.inc"

#ifdef RT_ENV_NEE
// CDF is stored after the photometry table in t9. Cell probabilities are
// evaluated from the uploaded float CDF itself, matching collapsed intervals.
float environmentCellArea(uint y) {
    return (2*PI/float(groups.x))*2*sin(PI*(float(y)+.5)/float(groups.y))*sin(PI/(2*float(groups.y)));
}
float environmentPdf(float3 direction) {
    float uniformShare=photometryProfile[groups.z-1];
    if(uniformShare>=1) return 1/(4*PI);
    float u=frac(.5+atan2(direction.z,direction.x)/(2*PI));
    float v=acos(clamp(direction.y,-1.,1.))/PI;
    uint x=min(uint(u*groups.x),groups.x-1), y=min(uint(v*groups.y),groups.y-1);
    uint i=y*groups.x+x;
    float c=photometryProfile[groups.z+i], previous=i ? photometryProfile[groups.z+i-1] : 0;
    return uniformShare/(4*PI)+(1-uniformShare)*max(0,c-previous)/environmentCellArea(y);
}
float3 environmentDirection(float u,float y) {
    float angle=2*PI*(u-.5), r=sqrt(max(0.,1-y*y));
    return float3(r*cos(angle),y,r*sin(angle));
}
float3 sampleEnvironment(inout uint state) {
    // The common float RNG can round its largest midpoint to exactly 1.
    // Keep CDF and intra-cell samples in the half-open interval [0,1).
    float choose=min(random(state),asfloat(0x3f7fffffu));
    float u=min(random(state),asfloat(0x3f7fffffu));
    float v=min(random(state),asfloat(0x3f7fffffu));
    float uniformShare=photometryProfile[groups.z-1];
    if(choose<uniformShare) return environmentDirection(u,1-2*v);
    float target=(choose-uniformShare)/(1-uniformShare);
    uint lo=0,hi=groups.w;
    [loop] while(lo<hi) {
        uint mid=lo+(hi-lo)/2;
        if(photometryProfile[groups.z+mid]<=target) lo=mid+1; else hi=mid;
    }
    uint i=min(lo,groups.w-1), x=i%groups.x, y=i/groups.x;
    float c0=cos(PI*float(y)/groups.y), c1=cos(PI*float(y+1)/groups.y);
    return environmentDirection((float(x)+u)/groups.x,lerp(c0,c1,v));
}
#endif
// pad1 also carries a nonnegative power / PDF. The upper bit tags
// triangle emitters without increasing the per-face buffer stride.
bool triangleEmitter(Quad q) { return (q.pad1&0x80000000u)!=0; }
float3 emitterAreaVector(Quad q) {
    return cross(q.u,q.v)*(triangleEmitter(q) ? .5 : 1.);
}
float3 emitterOffset(Quad q) {
    return (q.u+q.v)*(triangleEmitter(q) ? 1./3. : .5);
}
float3 sampleEmitter(Quad q,float a,float b) {
    if(triangleEmitter(q)) {
        float r=sqrt(a);
        a=r*(1-b);
        b=r*b;
    }
    return q.p+q.u*a+q.v*b;
}
#include "light_tree.hlsli"
#include "../include/rosen106.inc"
#include "../include/openpbr_metal.inc"
float lightPdf(uint qi,float3 from,float3 p,float3 n,float3 receiver) {
    float3 d=p-from; float d2=dot(d,d);
    if(d2==0 || control.w==0) return 0;
    float c=dot(n,-d*rsqrt(d2));
    Quad q=quads[qi];
    float probability;
    selectEmitter(from,receiver,qi,0,probability);
#ifdef RT_ROSEN106
    if(!triangleEmitter(q)) probability*=reverse106(q.p-from,q.u,q.v,p-q.p);
#endif
#ifdef RT_DAG
    float projected=auto_area(emitterAreaVector(q),-d*rsqrt(d2));
    return projected>0 ? probability*d2/projected : 0;
#elif RT_FORMULA & 1
    float projected=dot(emitterAreaVector(q),-d*rsqrt(d2));
    return projected>0 ? probability*d2/projected : 0;
#else
    return c>0 ? probability*d2/(length(emitterAreaVector(q))*c) : 0;
#endif
}
#include "../include/camera2d.h"
#if defined(RT_NILE_ALL) || defined(RT_INDIRECT_TAIL)
#include "../include/nile_bounce.inc"
#endif
float drawPath(inout uint rng,uint depth,uint slot,uint sampleId,uint key) {
    float u=random(rng);
    uint flags=control.z;
    bool useDim=depth<=4;
    if(flags & 1048576u) useDim=depth==1;
    if(flags & 2097152u) useDim=depth==1 && slot<3;
    if(flags & 4194304u) useDim=depth==1 && slot==0;
    [branch] if((flags & 32768u) && useDim) {
        uint dim=(depth-1)*7+slot;
        uint bits;
        [branch] if(flags & 0x80000000u) bits=pathShift(sampleId,dim,key);
        else bits=pathSobol(sampleId,dim,key);
        u=(bits+.5)/8388608.;
    }
    return u;
}
float3 cosineSample(float3 n,float u,float w) {
    float phi=2*PI*w, r=sqrt(u);
    float3 t=normalize(cross(abs(n.z)<0.9 ? float3(0,0,1) : float3(0,1,0),n));
    return normalize(t*(r*cos(phi))+cross(n,t)*(r*sin(phi))+n*sqrt(1-u));
}
#ifdef RT_FRESNEL150
#include "../include/fresnel150.inc"
#endif
float fresnel(float ci,float ei,float et,out float ct) {
    ct=0;
    float st2=(ei/et)*(ei/et)*max(0.0,1-ci*ci);
    if(st2>=1) return 1;
    ct=sqrt(1-st2);
#ifdef RT_FRESNEL150
    if(ei==1.0 && et==1.5) return fitted150(ci);
#endif
    float rs=(ei*ci-et*ct)/(ei*ci+et*ct), rp=(et*ci-ei*ct)/(et*ci+ei*ct);
    return (rs*rs+rp*rp)*0.5;
}
#ifdef RT_VOLUME
#include "medium_grid.hlsli"
#endif
float directional(Material m,float v) {
    float x=m.alpha<.25 ? 2.8*v/(v+.4)-1 : 2*v-1;
    float y=0;
    if(m.reduced==0) y=(((m.hi.w*x+m.hi.z)*x+m.hi.y)*x+m.hi.x);
    else if(m.alpha<.25) y=m.hi.y*x+m.hi.x;
    return (((y*x+m.lo.w)*x+m.lo.z)*x+m.lo.y)*x+m.lo.x;
}
float lightingMix(float3 p,float3 d,float3 n,float a) {
    float v=saturate(-dot(d,n)), sum=0, aligned=0;
    float3 r=reflect(d,n);
    for(uint i=0;i<control.w;++i) {
        Quad q=quads[lights[i]];
        float3 to=q.p+emitterOffset(q)-p;
        float d2=max(1e-10,dot(to,to));
        float3 l=to*rsqrt(d2);
        float omega=max(0.,-dot(emitterAreaVector(q),l))/d2;
        float3 c=emitterRadiance(q,-l);
        float w=omega*saturate(dot(n,l))*max(c.x,max(c.y,c.z));
        sum+=w;
        aligned+=w*saturate((dot(r,l)-.75)*4)/(1+omega);
    }
    float score=.54-a+.15*(1-v)+.16*aligned/max(sum,1e-10);
    return clamp(2.5*score,0.,.95);
}
#ifdef RT_GUIDE119
#ifdef RT_GUIDE_MASK
static uint guideCell119;
#endif
// Mixture of cosine and cosine folded into the half facing a pilot axis.
// A half turn around n preserves solid angle and the cosine term.
float guideSide119(float3 n,float3 wi) {
#ifdef RT_GUIDE_MASK
    if(((RT_GUIDE_MASK>>guideCell119)&1u)==0u) return 0.;
#endif
#if RT_GUIDE119 == 1
    float3 axis=float3(0.,0.,-1.);
#elif RT_GUIDE119 == 2
    float3 axis=float3(0.,1.,0.);
#else
    float3 axis=float3(0.,0.,1.);
#endif
    float3 t=axis-n*dot(axis,n);
    return dot(t,t)<1.e-6 ? 0. : sign(dot(t,wi));
}
float3 guide119(float3 n,float3 wi,float u) {
    return u<.25 && guideSide119(n,wi)<0. ? 2.*dot(n,wi)*n-wi : wi;
}
#endif
float proposalPdf(float a,float mixWeight,float3 n,float3 d,float3 wi) {
    float l=saturate(dot(n,wi));
#ifdef RT_GUIDE119
    if(mixWeight==0) return (l/PI)*(1.+.25*guideSide119(n,wi));
#else
    if(mixWeight==0) return l/PI;
#endif
    float v=saturate(-dot(n,d));
    float3 h=wi-d;
    float z=saturate((v+l)*(v+l)/max(1e-30,dot(h,h)));
    float q=1-(1-a*a)*z;
    float g=v+sqrt(a*a+(1-a*a)*v*v);
    return ((1-mixWeight)*l+mixWeight*a*a/(2*q*q*g))/PI;
}
float3 visibleReflection(float3 n,float3 d,float a,float u,float w) {
    float3 v=normalize(-d*a+n*((1-a)*saturate(-dot(n,d))));
    float z=1-u*(1+dot(n,v)), phi=2*PI*w;
    float3 t=normalize(cross(abs(n.z)<.9 ? float3(0,0,1) : float3(0,1,0),n));
    float3 h=v+n*z+(t*cos(phi)+cross(n,t)*sin(phi))*sqrt(max(0.,1-z*z));
    h=normalize(h*a+n*((1-a)*dot(n,h)));
    return normalize(reflect(d,h));
}
float ggxWeight(Material m,float3 n,float3 d,float3 wi) {
    float v=saturate(-dot(n,d)), l=saturate(dot(n,wi));
    float3 h=wi-d;
    float a=m.alpha*m.alpha;
    float q=1-(1-a)*saturate((v+l)*(v+l)/max(1e-30,dot(h,h)));
    float singleWeight=a/(q*q*(v+sqrt(a+(1-a)*v*v))*(l+sqrt(a+(1-a)*l*l)));
    if(m.invLoss==0) return singleWeight;
    return singleWeight+m.invLoss*(1-directional(m,v))*(1-directional(m,l));
}
// RGB base reflectance plus a neutral dielectric coat or grazing fabric sheen.
// Smooth masking at the true horizon. Sampling densities stay unchanged.
float horizonMask(float3 ng,float3 n,float3 wi) {
    float a=dot(ng,wi), b=dot(ng,n)*dot(n,wi);
    if(a<=0) return 0;
    if(a>=b) return 1;
    float x=a/b;
    return x*(1+x*(1-x));
}
// RGL acrylic felt. Mitsuba eval includes the outgoing cosine.
// The fitted quantity here is pi times BRDF, without that cosine.
float3 feltResponse(float a,float b,float cosine) {
    a=clamp(a,.05,1.); b=clamp(b,.05,1.);
    float s=2-a-b, p=(1-a)*(1-b), d=cosine-a*b;
    float h=(a+b)*(a+b)/max(1e-6,2*(1+cosine));
    h=saturate(h);
    float h4=h*h*h*h, h16=h4*h4*h4*h4;
    float g=1/(a*b+.012), retro=1/(1.02-cosine);
    float3 value=0;
#define FELT_TERM(term,r,gc,b) value= value + float3(r,gc,b)*(term);
#include "../include/felt_fit.inc"
#undef FELT_TERM
    return max(0.,value);
}
#include "../include/surface_optics.inc"
#include "../include/frame_moments.inc"
float3 finishTint(Material m, float3 n, float3 d, float3 wi, float3 warp,float3 weft,float coverage) {
    if(m.texturePad.y==17) {
        float3 slope=float3(.56657041,.47098410,.41356393)*.55;
        return m.color*(1+slope*(.669333333-max(.2,-dot(n,d))))*
                       (1+slope*(.669333333-max(.2,dot(n,wi))));
    }
    if(m.texturePad.x==0) return m.color*ggxWeight(m,n,d,wi);
    float x=1-sqrt(saturate(.5*(1-dot(d,wi))));
    float edge=x*x*x*x*x;
    if(m.texturePad.x==5u) return openPbrMetal(m.color,d,wi)*ggxWeight(m,n,d,wi);
    if(m.texturePad.y==6 || m.texturePad.y==9 || (m.texturePad.y>=12 && m.texturePad.y<=15)) {
        float loss=.72*m.alpha, avg=1-loss/3;
        float v=1-loss*(1-saturate(-dot(n,d)));
        float l=1-loss*(1-saturate(dot(n,wi)));
        float3 body=m.color, albedo=m.color;
        float fuzz=0;
        if(m.texturePad.y>=12) {
            float3 tau=.065*(1-.8*saturate(m.color));
            float path=1/max(.2,-dot(n,d))+1/max(.2,dot(n,wi));
            body*=exp(-tau*path);
            albedo=saturate(m.color)*exp(-tau);
            fuzz=.16*edge;
        }
        float3 gain=body*albedo*avg/(1-albedo*(1-avg));
        float weave=1;
        if(m.texturePad.y==9 || m.texturePad.y>=12) {
            float3 t=dot(warp,warp)>0 ? warp : normalize(cross(n,abs(n.z)<.95 ? float3(0,0,1) : float3(0,1,0))), b=cross(n,t);
            // Under shear the two yarns need not be perpendicular.
            float u=.72*dot(t,d)*dot(t,wi)-.24*dot(b,d)*dot(b,wi);
            float3 c=cross(n,weft);
            float w=.72*dot(weft,d)*dot(weft,wi)-.24*dot(c,d)*dot(c,wi);
            weave+=coverage*u+(1-coverage)*w;
        }
        float3 cloth=(1-fuzz)*(weave*body*v*l/avg+gain*(1-v)*(1-l)/(1-avg))+fuzz;
        if(m.texturePad.y>=13)
            cloth=cloth*.55+m.color*feltResponse(-dot(n,d),dot(n,wi),-dot(d,wi))*.45;
        return cloth;
    }
    if(m.texturePad.x==2) return m.color*.94+edge*m.alpha+
        (m.texturePad.y==4 ? .065*pow(saturate(1-abs(dot(n,d))),2) : 0);
    float f=.04+.96*edge;
    if(m.texturePad.y==8 || m.texturePad.y==16) {
        float pass=.96*.96*(1-pow(1-saturate(-dot(n,d)),5))*(1-pow(1-saturate(dot(n,wi)),5));
        float3 spec=m.texturePad.y==16 ? float3(1.21444354,1.03830588,.74725057) : float3(1,1,1);
        return m.color*pass/(1-m.color*(.04+.96/21))+(spec*(1-edge)+edge)*(f*ggxWeight(m,n,d,wi));
    }
    return m.color*((1-f)*.96)+f*ggxWeight(m,n,d,wi);
}
// Same XZ occupancy proof as ClearSegments::clear. No closest-hit query
// depends on this table; uncertain shadow segments always use the AS.
bool clearSegment(float3 a,float3 b,float distance) {
    uint k=groups.w;
    float2 lo=asfloat(uint2(lights[k],lights[k+1]));
    float2 hi=asfloat(uint2(lights[k+2],lights[k+3]));
    float base=asfloat(lights[k+4]),top=asfloat(lights[k+5]);
    if(b.y-a.y<=.25*distance || a.y<=base ||
       any(min(a.xz,b.xz)<=lo) || any(max(a.xz,b.xz)>=hi)) return false;
    if(a.y>top) return true;
    float2 scale=asfloat(uint2(lights[k+6],lights[k+7]));
    float2 c=a.xz+(b.xz-a.xz)*min(1.,(top-a.y)/(b.y-a.y));
    uint2 l=uint2(clamp((min(a.xz,c)-lo)*scale,0,127));
    uint2 h=uint2(clamp((max(a.xz,c)-lo)*scale,0,127))+1;
    k+=8;
    return lights[k+129*h.y+h.x]+lights[k+129*l.y+l.x]==
           lights[k+129*l.y+h.x]+lights[k+129*h.y+l.x];
}

#ifdef RT_CHECKER
// World-space box projection. The largest singular value gives an isotropic
// mip footprint from the two projected UV gradients.
float checkerLod(float3 p,float3 normal,float3 ray,float radius) {
    float3 a=abs(normal), gu,gv;
    if(a.x>=a.y && a.x>=a.z) { gu=float3(0,.5,0); gv=float3(0,0,.5); }
    else if(a.y>=a.z) { gu=float3(.5,0,0); gv=float3(0,0,.5); }
    else { gu=float3(.5,0,0); gv=float3(0,.5,0); }
    float nd=dot(normal,ray);
    nd=(nd<0 ? -1 : 1)*max(abs(nd),1e-5);
    gu-=normal*(dot(gu,ray)/nd);
    gv-=normal*(dot(gv,ray)/nd);
    float x=dot(gu,gu), y=dot(gv,gv), z=dot(gu,gv);
    float major=sqrt(max(0,.5*(x+y+sqrt((x-y)*(x-y)+4*z*z))));
    return log2(max(1e-12,2*radius*256*major));
}
float2 checkerUv(float3 p,float3 n) {
    float3 a=abs(n);
    return .5*(a.x>=a.y && a.x>=a.z ? p.yz : a.y>=a.z ? p.xz : p.xy);
}
float smoothNormalVariance(Hit h,float3 p,float radius) {
    if(h.quadIndex==0xffffffffu || radius<=0) return 0;
    Quad q=quads[h.quadIndex];
    float uu=dot(q.u,q.u),uv=dot(q.u,q.v),vv=dot(q.v,q.v),det=uu*vv-uv*uv;
    if(det<=1e-12) return 0;
    float3 w=p-q.p;
    float a=(dot(w,q.u)*vv-dot(w,q.v)*uv)/det;
    float b=(dot(w,q.v)*uu-dot(w,q.u)*uv)/det;
    float3 raw=q.n0+a*q.nU+b*q.nV;
    float rawLength=length(raw);
    if(rawLength<1e-6) return 0;
    float3 n=raw/rawLength;
    float3 geometric=normalize(cross(q.u,q.v));
    if(dot(n,geometric)<0) n=-n;
    float3 da=(q.nU-n*dot(n,q.nU))/rawLength;
    float3 db=(q.nV-n*dot(n,q.nV))/rawLength;
    float3 ga=(q.u*vv-q.v*uv)/det,gb=(q.v*uu-q.u*uv)/det;
    float grad2=dot(da,da)*dot(ga,ga)+dot(db,db)*dot(gb,gb)+2*dot(da,db)*dot(ga,gb);
    return clamp(.25*radius*radius*max(0,grad2),0,.25);
}
float albedoLod(Hit h,Material m,float radius) {
    uint width,height,layers,mips; checkerTexture.GetDimensions(0,width,height,layers,mips);
    float density=0;
    if(h.quadIndex!=0xffffffffu) {
        Quad q=quads[h.quadIndex];
        float det=q.uvU.x*q.uvV.y-q.uvU.y*q.uvV.x;
        if(abs(det)>1e-8) {
            float3 du=(q.u*q.uvV.y-q.v*q.uvU.y)/det;
            float3 dv=(q.v*q.uvU.x-q.u*q.uvV.x)/det;
            density=max(width*abs(m.uvScale.x)/max(length(du),1e-8),height*abs(m.uvScale.y)/max(length(dv),1e-8));
        }
    } else {
        Sphere s=spheres[h.primitive&0x7fffffffu];
        density=max(width*abs(m.uvScale.x)/(2*PI*s.radius),height*abs(m.uvScale.y)/(PI*s.radius));
    }
    return clamp(log2(max(1,2*radius*density)),0,float(max(1,mips)-1));
}
#endif
#ifdef RT_LIGHT_MIX
// Each dispatch thread owns one pixel across every layer, so these UAV
// read-modify-writes never overlap another thread's addresses.
void accumulateLightMix(uint light,uint pixel,float3 contribution) {
    uint index=(light+1)*dimensions.x*dimensions.y+pixel;
    outputImage[index]=float4(outputImage[index].xyz+contribution,0);
}
#endif
uint samplingTile(uint pixelIndex) {
    return ((pixelIndex%dimensions.x)>>4)+((pixelIndex/dimensions.x)>>4)*((dimensions.x+15)>>4);
}

// Sparse 256-face pages. Zero means no identity or distance data.
// A high bit marks a distance-only page with four bytes per word.
uint clothRecord(uint base,uint face) {
    [branch] if(base==0) return 0;
    uint page=asuint(photometryProfile[base+(face>>8)]);
    [branch] if(page==0) return 0;
    uint localFace=face&255u;
    [branch] if(page&0x80000000u) {
        uint word=asuint(photometryProfile[(page&0x7fffffffu)+(localFace>>2)]);
        return (word>>((localFace&3u)*8))&31u;
    }
    return asuint(photometryProfile[page+localFace]);
}

bool sameClothObject(uint base,uint a,uint b) {
    return (clothRecord(base,a)>>5)==(clothRecord(base,b)>>5);
}

float3 clothWeights(Quad f,float3 n,float area,float3 pos) {
    float u=dot(cross(pos-f.p,f.v),n);
    float v=dot(cross(f.u,pos-f.p),n);
    return float3(area-u-v,u,v);
}

// Walk through adjacent faces without issuing another inline ray query.
// If the target is unreachable, neither output is changed.
float3 clothRotate(float3 v,float3 a,float3 t,float3 b,float3 u) {
    return u*dot(t,v)+cross(b,u)*dot(cross(a,t),v)+b*dot(a,v);
}
void walkCloth(inout float3 pos,inout uint face,float3 target,uint maxEdges,float3 entryNormal,uint turnDegrees,
               bool follow,float3 tangent,out float3 finalN,out float3 finalT) {
    finalN=entryNormal;
    finalT=tangent;
    float turnCos=turnDegrees ? cos(float(turnDegrees)*(PI/180.0)) : -1;
    uint id=face;
    float3 start=pos, previousNormal=0;
    uint previousFace=0xffffffffu;
    [loop] for(uint stepIndex=0;stepIndex<=maxEdges;++stepIndex) {
        Quad f=quads[id];
        float3 n=cross(f.u,f.v);
        float area=length(n);
        if(!(area>1e-15)) return;
        n/=area;
        // Rotate on arrival. Avoid fetching and normalizing the next
        // triangle twice for every crossed edge.
        if(stepIndex>0) {
            if(turnDegrees && dot(entryNormal,n)<turnCos-1e-6) return;
            float cosine=dot(previousNormal,n);
            // CPU adjacency enforces each material's cutoff (up to 90 degrees).
            // Guard FP32 reconstruction before dividing by 1 + cosine.
            if(!(cosine>-.001)) return;
            float3 axis=cross(previousNormal,n);
            float3 rest=target-start, turn=cross(axis,rest);
            target=start+rest+turn+cross(axis,turn)/(1+cosine);
            if(follow) {
                float3 dt=cross(axis,tangent);
                tangent=tangent+dt+cross(axis,dt)/(1+cosine);
            }
        }
        float3 endB=clothWeights(f,n,area,target);
        if(all(endB>=0)) {
            if(follow) {
                finalN=n;
                finalT=normalize(tangent-n*dot(n,tangent));
            }
            pos=target-n*dot(target-f.p,n);
            face=id;
            return;
        }
        if(stepIndex==maxEdges) return;
        float3 startB=max(0.,clothWeights(f,n,area,start));
        float fraction=2;
        uint side=0;
        [unroll] for(uint k=0;k<3;++k) if(endB[k]<0) {
            float ratio=startB[k]/(startB[k]-endB[k]);
            if(ratio<fraction) { side=k; fraction=ratio; }
        }
        uint packed=side==0 ? f.pad0 : side==1 ? ((f.pad0>>21)|(f.pad1<<11)) : (f.pad1>>10);
        int delta=asint(packed<<11)>>11;
        if(delta==0 || fraction>1) return;
        uint nextFace=uint(int(id)+delta);
        if(nextFace==previousFace) return;
        previousFace=id;
        previousNormal=n;
        id=nextFace;
        start+=fraction*(target-start);
    }
}
// Per invocation sums and per camera sample routing.
static float3 lobeBins[7];
static bool frameGlossy;
static float3 frameIndirect;
static float3 diffuseTail;
static uint tailFace=0xffffffffu, tailCount=0;
static float4 tailHistory;
static float4 giMean,giStats,giPool,giPoint;
static float4 giEnd,giSurface;
// Static-view specialization drops reprojection and export state.
#ifdef RT_GI_STATIC
bool giCompactMode() { return true; }
bool giExporting() { return false; }
bool giHasPrior() { return false; }
#else
bool giCompactMode() { return (control.y&0x1000u)!=0; }
bool giExporting() { return (control.y&0x40800u)!=0; }
bool giHasPrior() { return (control.y&0x80000u)!=0; }
#endif
uint giLive(uint area) {
    if(!giHasPrior()) return 7u*area;
    return giCompactMode() ? 13u*area+8u : 10u*area+4u;
}
float4 giGlossRecord(Material m,float3 n,float3 d,float3 wi,float mixWeight) {
    float pdf=proposalPdf(m.alpha,mixWeight,n,d,wi);
    return float4(m.color*(ggxWeight(m,n,d,wi)*max(0,dot(n,wi))/PI),-pdf);
}
static bool reuseGI;
static float4 frameGuide, frameSurface;
#ifdef RT_LIVE
#include "../include/live_history.inc"
static float liveDepth;
static float3 liveMirrorNormal;
#endif
static float3 frameReflection;
static bool splitFilter;
static float frameGlossY, frameBounceY;
static uint primaryLobe;
static uint primaryBin;
bool materialWaves() { return (control.z&32u)!=0 && giCompactMode(); }
uint materialBin(uint i,uint size) { return asuint(outputImage[4u*size+i].w)&3u; }
static float3 coatShare;
float3 layeredTint(uint depth, Material m,float3 n,float3 d,float3 wi,float3 warp,float3 weft,float coverage) {
    if(m.texturePad.y==22u) {
        float coat=sfWoodCoat(n,warp,-d,wi,m.alpha);
        float3 wood=m.color*sfWoodBase(n,-d,wi)+coat;
        if(((dimensions.w >> 24)>=6u || splitFilter) && depth==1) coatShare=coat/max(wood,1e-30);
        return wood;
    }
    bool sheen=m.texturePad.x==3u;
    if(sheen) m.texturePad.x=2u;
    float3 total=finishTint(m,n,d,wi,warp,weft,coverage);
    if(sheen) {
        float3 fiber=(m.color*.65+.35)*sfSheen(n,warp,-d,wi);
        total=total*.94+fiber;
        if(splitFilter && depth==1) coatShare=saturate(fiber/max(total,1e-30));
        return total;
    }
    if (((dimensions.w >> 24)>=6u || splitFilter) && depth==1 && m.texturePad.x==1) {
        float x=1-sqrt(saturate(.5*(1-dot(d,wi))));
        float edge=x*x*x*x*x;
        float3 spec=m.texturePad.y==16 ? float3(1.21444354,1.03830588,.74725057) : float3(1,1,1);
        float3 coat=(spec*(1-edge)+edge)*((.04+.96*edge)*ggxWeight(m,n,d,wi));
        coatShare=saturate(coat/max(total,1e-30));
    }
    return total;
}

// Group zero (sky) stays in registers. Each thread exclusively owns its
// pixel in the other source planes, including camera and delta hits.
static uint mixPixel;
void addSourceLobe(uint source, uint component, float3 value) {
    uint address=(1+7*source+component)*dimensions.x*dimensions.y+mixPixel;
    outputImage[address]=float4(outputImage[address].xyz+value,0);
}
float3 transportValue(uint endpoint, float3 value, inout float3 bins[4], uint source=0) {
    uint passIndex = dimensions.w >> 24;
    uint layer = min(endpoint, 4u);
    if(splitFilter && endpoint>1)
        frameReflection+=primaryLobe!=0 ? value : value*coatShare;
    if (passIndex >= 6u) {
        uint index=endpoint==1 ? 6u : (primaryLobe==1 && endpoint>2 ? 2u : primaryLobe);
        float3 coat=value*coatShare;
        if(passIndex==7u && source!=0) {
            addSourceLobe(source,index,value-coat);
            if(any(coat!=0)) addSourceLobe(source,5,coat);
            return value;
        }
        [unroll] for (uint j=0;j<7;++j)
            if (j==index) lobeBins[j]+=value-coat;
        lobeBins[5]+=coat;
        return value;
    }
    if (passIndex == 5u) {
        [unroll] for (uint i=0; i<4; ++i)
            if (i+1 == layer) bins[i] += value;
        return value;
    }
    return passIndex == 0 || passIndex == layer ? value : 0;
}

#if defined(RT_WAVE_FILTER) && defined(RT_CHECKER)
// Match all four arguments bitwise. Preserve native fractional LOD and
// interpolation rather than recomputing weights in shader arithmetic.
float3 waveFiltered(float2 uv,uint layer,float lod) {
    uint4 groupMask=WaveMatch(uint4(asuint(uv),layer,asuint(lod)));
    uint owner=groupMask.x!=0 ? firstbitlow(groupMask.x) :
               groupMask.y!=0 ? 32u+firstbitlow(groupMask.y) :
               groupMask.z!=0 ? 64u+firstbitlow(groupMask.z) : 96u+firstbitlow(groupMask.w);
    float3 value=0;
    [branch] if(WaveGetLaneIndex()==owner)
        value=checkerTexture.SampleLevel(checkerSampler,float3(uv,layer),lod).rgb;
    return WaveReadLaneAt(value,owner);
}
#endif
#if defined(RT_COLLAB) && defined(RT_CHECKER)
// A pair of active lanes in the same mip-zero footprint fetches one
// row each. Preserve the hardware path at discontinuities and other LODs.
float3 pairedFilter(float2 uv,uint layer,float lod) {
    uint w,h,l,m;
    checkerTexture.GetDimensions(0,w,h,l,m);
    float2 p=frac(uv)*float2(w,h)-0.5;
    int2 cell=int2(floor(p));
    uint lane=WaveGetLaneIndex(), other=lane^1u;
    uint4 live=WaveActiveBallot(true);
    if((live[other/32]&(1u<<(other%32)))==0) other=lane;
    int2 peerCell=WaveReadLaneAt(cell,other);
    uint peerLayer=WaveReadLaneAt(layer,other);
    float peerLod=WaveReadLaneAt(lod,other);
    if(other!=lane && layer==peerLayer && all(cell==peerCell) && lod==0 && peerLod==0) {
        int2 size=int2(w,h);
        int2 xy=(cell+int2(0,lane&1u)+size)%size;
        float3 left=checkerTexture.Load(int4(xy,layer,0)).rgb;
        float3 rightTap=checkerTexture.Load(int4((xy+int2(1,0))%size,layer,0)).rgb;
        float3 pl=WaveReadLaneAt(left,other),pr=WaveReadLaneAt(rightTap,other);
        float2 f=frac(p);
        float3 own=lerp(left,rightTap,f.x),peer=lerp(pl,pr,f.x);
        return (lane&1u)==0 ? lerp(own,peer,f.y) : lerp(peer,own,f.y);
    }
    return checkerTexture.SampleLevel(checkerSampler,float3(uv,layer),lod).rgb;
}
#endif
float3 trace(float3 o,float3 d,inout uint rng,inout uint4 counts,inout float omitted, inout float3 bins[4], inout uint shadowRng,uint sampleId,uint pixelKey,uint pixelSpp,uint pixelIndex
#if RT_PROBE == 7
             ,out PathGuide guide, Hit centerHit, bool reuseCenterHit
#endif
             ) {
#if RT_PROBE == 7
    guide.normal=0; guide.viewZ=0; guide.roughness=1; guide.kind=0xffffffffu;
    guide.diffuseHitDistance=1e6; guide.specularHitDistance=1e6;
    bool primarySpecular=false;
#endif
    float remaining=lens.z;
    mixPixel=pixelIndex; primaryLobe=0; coatShare=0;
    bool glossyPath=false, bouncedPath=false;
    float3 firstLighting=0;
    bool collectTail=false, freshGI=false;
    float3 giStart=0; float4 giCandidate=0;
    float4 nextVertex=0;
#ifdef RT_INDIRECT_TAIL
    float3 directPart=0;
    bool tailDiffuse=false;
#endif
    float3 result=0, beta=1, previous=0, previousN=0;
    float previousPdf=0, etaScale=1;
#ifdef RT_CHECKER
    float coneRadius=0, coneSpread=lens.x/dimensions.x;
#endif
#ifdef RT_SPECTRAL
    uint spectralState=0;
#endif
#ifdef RT_SPECTRAL_PAIR
    SpectralPair response=spectralPairs[0];
    float3 secondResult=0;
#endif
#ifdef RT_SPECTRAL_DEPTHS
    uint lastRecorded=0;
    uint4 cutoffs=spectralCutoffs();
#endif
    bool delta=true;
#ifdef RT_OPSR_256
    float roughProduct=1;
#endif
#ifdef RT_TRANSPORT_POLICY
    bool bsdfOnly=false;
#endif
#ifdef RT_ENV_NEE
    bool previousEnvironmentNee=false;
    uint environmentRng=hash(rng^pixelIndex^sampleId^0x9e3779b9u);
#endif
#ifdef RT_MATERIAL_ORDER
    uint rayClass=0;
#endif
    for(uint depth=1;depth<=(dimensions.w & 0xffffffu);++depth) {
#ifdef RT_INDIRECT_TAIL
        if(depth==2) directPart=result;
#endif
        if(depth==2) bouncedPath=true;
#ifdef RT_ROOM_CONNECTIONS
        if(depth==3 && !reachesEmitter(o,d)) break;
#endif
        Hit h;
#if RT_PROBE == 7
        if(depth==1 && reuseCenterHit) h=centerHit;
        else {
            if(depth==1 && intensity.z>.5) InterlockedAdd(counters[6],1u);
            h=intersect(o,d,1e-6,1e30,false);
        }
#else
        float limitT=1e30;
#ifdef RT_ROUTE_SECONDARY
        // GPU-local routing. The existing full-range retry handles misses.
#ifdef RT_FLOOR_ONLY
        if(depth==2 && !delta && d.y<-.8) {
#else
        if(depth==2 && !delta && abs(d.y)>.55) {
#endif
            float t=((d.y<0 ? -.03 : 3.24)-o.y)/d.y;
            if(t>.001 && t<3.5) limitT=t;
        }
#endif
#ifdef RT_OPAQUE_WITNESS
        bool screen=(control.y&0x00020000u)!=0;
        bool seedPass=(temporal.z&65535u)==0;
        uint visibility=7u*dimensions.x*dimensions.y+pixelIndex;
        [branch] if(screen && !seedPass) {
            if(depth==1) {
                // Jitter can move the ray off this face. Reuse its plane
                // only as a bound and still find any closer geometry.
                float4 rec=outputImage[visibility];
                float invT=dot(d,rec.yzw);
                if(invT>1e-29 && invT<1e6) limitT=1.01/invT;
            } else if(depth==2 && delta && dot(d,previousN)>0) {
                limitT=reflectionLimit(o-eye.xyz,d,forward.xyz,right.xyz,up.xyz,lens.x,dimensions.x,dimensions.y,(control.y&0x4000u)!=0 && (temporal.z&65535u)>1u);
            }
        }
#endif
#ifdef RT_STEREO
        uint pixels=dimensions.x*dimensions.y;
        uint addr=pixelIndex+(2u*uint(abs(right.w))-1u)*pixels;
        [branch] if(depth==1 && right.w>0) {
            float4 a=outputImage[addr], b=outputImage[addr+pixels];
            h=(Hit)0;
            h.t=a.x; h.n=a.yzw; h.uv=b.xy;
            h.material=asuint(b.z); h.primitive=h.quadIndex=asuint(b.w);
            h.found=h.quadIndex!=0xffffffffu;
        } else {
#endif
#ifdef RT_ROOM_BEAM
        bool certified=false;
        [branch] if(depth==1) certified=beamHit(o,d,pixelIndex,h);
#ifdef RT_BEAM_AUDIT
        if(depth==1) {
            Hit original=intersect(o,d,1e-6,1e30,false);
            return certified ? float3(1,(!original.found || original.instance!=h.instance) ? 1 : 0,
                                      abs(h.t-original.t)) : 0;
        }
#endif
        [branch] if(!certified)
#endif
#ifdef RT_RAY_PACK
        {
            uint src=packetPeer(d);
            float3 ro=WaveReadLaneAt(o,src),rd=WaveReadLaneAt(d,src);
#ifdef RT_CLAS_TRIANGLES
            // Keep only intersection attributes across the shuffle.
            RayDesc r={ro,1e-6,rd,WaveReadLaneAt(limitT,src)};
            RayQuery<RAY_FLAG_FORCE_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES,0x2> rq;
            rq.TraceRayInline(world,RAY_FLAG_NONE,0xff,r);
            rq.Proceed();
            bool found=rq.CommittedStatus()!=COMMITTED_NOTHING;
            uint face=0xffffffffu, prim=0, inst=0;
            float2 uv=0; float t=0;
            if(found) {
                face=rq.CommittedGeometryIndex(); prim=rq.CommittedPrimitiveIndex();
                inst=rq.CommittedInstanceIndex(); uv=rq.CommittedTriangleBarycentrics();
                t=rq.CommittedRayT();
            }
            h=(Hit)0;
            face=WaveReadLaneAt(face,src); prim=WaveReadLaneAt(prim,src);
            uv=WaveReadLaneAt(uv,src); h.t=WaveReadLaneAt(t,src);
            h.instance=WaveReadLaneAt(inst,src);
            h.found=face!=0xffffffffu;
            if(h.found) {
                Quad q=quads[face];
                if(prim%2==1) uv=float2(uv.x+uv.y,1-uv.x);
                h.material=q.material; h.primitive=h.quadIndex=face;
                h.uv=q.uv0+uv.x*q.uvU+uv.y*q.uvV;
                h.n=normalize(q.n0+uv.x*q.nU+uv.y*q.nV);
                if(dot(h.n,normalize(cross(q.u,q.v)))<0) h.n=-h.n;
            }
#else
            Hit sorted=intersect(ro,rd,1e-6,WaveReadLaneAt(limitT,src),false);
            h.t=WaveReadLaneAt(sorted.t,src);
            h.n=WaveReadLaneAt(sorted.n,src);
            h.uv=WaveReadLaneAt(sorted.uv,src);
            h.material=WaveReadLaneAt(sorted.material,src);
            h.quadIndex=WaveReadLaneAt(sorted.quadIndex,src);
            h.primitive=WaveReadLaneAt(sorted.primitive,src);
            h.instance=WaveReadLaneAt(sorted.instance,src);
            h.found=WaveReadLaneAt(uint(sorted.found),src)!=0;
#ifdef RT_CHECKER
            h.curvature=WaveReadLaneAt(sorted.curvature,src);
#endif
#endif
        }
#elif defined(RT_CLAS_ORDER)
        {
            // One compare-exchange across wave halves, only for live partners.
            // Reverse the same permutation after traversal to keep RNG and BSDF local.
            uint lane=WaveGetLaneIndex(), halfWidth=WaveGetLaneCount()/2;
            uint partner=lane^halfWidth;
            uint4 active=WaveActiveBallot(true);
            bool both=(active[partner/32] & (1u<<(partner%32)))!=0;
            uint other=both ? partner : lane;
#ifdef RT_MATERIAL_ORDER
            // Sort live pairs by event, GGX alpha bucket and material, then direction.
            uint sortKey=(rayClass<<1)|uint(d.x<0);
            uint peerKey=WaveReadLaneAt(sortKey,other);
            bool swapPair=lane<halfWidth ? sortKey>peerKey : sortKey<peerKey;
#else
            bool negative=d.x<0;
            bool opposite=WaveReadLaneAt(uint(negative),other)!=0;
            uint peerDepth=WaveReadLaneAt(depth,other);
            bool swapPair=depth>1 && peerDepth>1 && negative!=opposite && (negative==(lane<halfWidth));
#endif
            uint src=swapPair ? other : lane;
            float3 ro=WaveReadLaneAt(o,src),rd=WaveReadLaneAt(d,src);
            Hit sorted=intersect(ro,rd,1e-6,WaveReadLaneAt(limitT,src),false);
            h.t=WaveReadLaneAt(sorted.t,src);
            h.n=WaveReadLaneAt(sorted.n,src);
            h.uv=WaveReadLaneAt(sorted.uv,src);
            h.material=WaveReadLaneAt(sorted.material,src);
            h.quadIndex=WaveReadLaneAt(sorted.quadIndex,src);
            h.primitive=WaveReadLaneAt(sorted.primitive,src);
            h.instance=WaveReadLaneAt(sorted.instance,src);
            h.found=WaveReadLaneAt(uint(sorted.found),src)!=0;
#ifdef RT_CHECKER
            h.curvature=WaveReadLaneAt(sorted.curvature,src);
#endif
        }
#else
        h=intersect(o,d,1e-6,limitT,false);
#endif
#ifdef RT_STEREO
        if(depth==1 && right.w<0) {
            outputImage[addr]=float4(h.t,h.n);
            outputImage[addr+pixels]=float4(h.uv,asfloat(h.material),asfloat(h.found?h.quadIndex:0xffffffffu));
        }
        }
#endif
        [branch] if(!h.found && limitT<1e30) h=intersect(o,d,1e-6,1e30,false);
#ifdef RT_OPAQUE_WITNESS
        if(screen && seedPass && depth==1 && sampleId==0) {
            float4 rec=0;
            if(h.found && h.quadIndex!=0xffffffffu) {
                Quad face=quads[h.quadIndex];
                // Store the visible face as an eye-relative plane n.X=1.
                float3 plane=cross(face.u,face.v);
                float scale=dot(face.p-o,plane);
                if(abs(scale)>1e-20) rec=float4(h.t,plane/scale);
            }
            outputImage[visibility]=rec;
        }
#endif
#endif
#ifdef RT_VOLUME
        float limit=h.found ? h.t : 1e30, collision;
        if(volume[7]==0) {
            beta*=absorptionSegment(o,d,depth==1 ? o : previous,h,limit);
            if(!any(beta>0)) break;
        } else {
            float target=-log(max(1-random(rng),2.98023224e-8))/volume[6];
            walkGrid(o,d,limit,target,collision);
            if(collision<limit) {
                if(depth==(dimensions.w & 0xffffffu)) break;
                float3 pointInFog=o+d*collision;
                beta*=volume[7];
                // Advance the sampler even when this layer excludes the contribution.
                float3 fogLight=beta*volumeDirect(pointInFog,d,rng,counts);
                result+=transportValue(depth+1,fogLight,bins);
                float3 scattered=scatterHG(d,rng);
                previous=pointInFog;
                previousPdf=hg(dot(d,scattered));
                delta=false;
                o=pointInFog; d=scattered; ++counts.w;
                continue;
            }
        }
#endif
        if(!h.found) {
            float3 environment=beta*environmentRadiance(d);
#ifdef RT_ENV_NEE
            if(previousEnvironmentNee && !delta)
                environment*=powerWeight(previousPdf,environmentPdf(d));
#endif
#ifdef RT_LIGHT_MIX
            bins[1]+=environment;
#endif
            result+=transportValue(depth,environment,bins);
            break;
        }
        float3 p=o+d*h.t;
        if(depth==2 && freshGI && giExporting() && h.quadIndex!=0xffffffffu) {
            if(materials[h.material].kind==0) nextVertex=float4(p,asfloat(h.quadIndex+1u));
        }
#ifdef RT_OPAQUE_WITNESS
#ifndef RT_NO_REPROJECT
        [branch] if((control.y&0x2000u)==0 && depth==1 && sampleId==0 && (control.y&0x000c0000u)==0x00080000u && (temporal.z&65535u)==0) {
            uint base=7u*dimensions.x*dimensions.y;
            float3 dv=p-outputImage[base].xyz;
            uint addr=priorPixel(dv,outputImage[base+1].xyz,outputImage[base+2].xyz,outputImage[base+3].xyz,
                                 lens.x,dimensions.x,dimensions.y);
            if(addr!=0xffffffffu) {
                float4 rec=outputImage[base+4+addr];
                if(abs(length(dv)-rec.z)<0.02*rec.z) {
                    primaryBlocker=asuint(rec.x);
                    backupBlocker=asuint(rec.y);
                }
            }
        }
#endif
#endif
#ifdef RT_VOLUME
        // A rounded hit just inside a boundary would attenuate even reflected rays.
        if(h.quadIndex!=0xffffffffu) {
            Quad face=quads[h.quadIndex];
            float3 plane=normalize(cross(face.u,face.v));
            p+=plane*dot(face.p-p,plane);
        }
#endif
#if RT_PROBE == 7
        if(depth==1) {
            Material primary=materials[h.material];
            guide.kind=primary.kind;
            guide.normal=dot(h.n,d)<0 ? h.n : -h.n;
            guide.viewZ=dot(p-eye.xyz,forward.xyz);
            guide.roughness=primary.kind==4 ? sqrt(saturate(primary.alpha)) : ((primary.kind==1 || primary.kind==2) ? 0 : 1);
            primarySpecular=primary.kind==1 || primary.kind==2 || primary.kind==4;
        } else if(depth==2) {
            if(primarySpecular) guide.specularHitDistance=h.t;
            else guide.diffuseHitDistance=h.t;
        }
#endif
#ifdef RT_SER
        // Primary paths are already coherent or binned. Reorder once
        // after their first scattered segment, before loading the BSDF.
#ifdef RT_GI_STATIC
        if(depth==2) dx::MaybeReorderThread(h.material, 5);
#else
        if(control.z & 16u) dx::MaybeReorderThread(h.material, 4);
#endif
#endif
        Material m=materials[h.material];
#ifdef RT_OPSR_256
        // Weier et al. (2021), eq. 11. Accumulate original, not filtered, alpha.
        float originalAlpha=m.kind==4 ? saturate(m.alpha) : (m.kind==0 ? 1.0 : 0.0);
        if(m.kind==4 && roughProduct<1)
            m.alpha=1-(1-originalAlpha)*roughProduct;
        roughProduct*=1-(RT_OPSR_256/256.0)*originalAlpha;
#endif
#ifdef RT_ROOM_CONNECTIONS
        // The last continuation can only contribute via a lamp in this black room.
        if(depth==2 && m.kind!=3 && h.blocked==((1u<<control.w)-1u)) break;
#endif
#ifdef RT_ROOM_STILL
        m.texturePad=uint2(m.texturePad.x&1u,0u);
#endif
        if(depth==1 && sampleId==0 && materialWaves())
            primaryBin=m.kind==2 ? 3u : m.kind==1 ? 2u : m.kind==4 ? 1u : 0u;
#ifdef RT_SCENE_PLAIN
        m.texturePad=0;
#endif
#ifdef RT_SCENE_OPAQUE
        if(m.kind==1 || m.kind==2) m.kind=0;
#endif
        if(depth==1) {
            glossyPath=m.kind==1 || m.kind==2 || m.kind==4;
            frameGlossy=frameGlossy || glossyPath;
#ifdef RT_LIVE
            if(sampleId==0) {
                liveDepth=dot(p-eye.xyz,forward.xyz);
                liveMirrorNormal=(groups.z==3 && m.kind==1) ? h.n : 0;
            }
#endif
            if(sampleId==0) frameGuide=float4(dot(h.n,d)<0 ? h.n : -h.n,h.t);
        }
#ifdef RT_LIVE
        // Unfold one ideal reflection. The virtual surface is stationary
        // behind a planar mirror, including when the camera rotates.
        if(depth==2 && dot(liveMirrorNormal,liveMirrorNormal)>0.5) {
            liveDepth+=h.t*dot(reflect(d,liveMirrorNormal),forward.xyz);
            frameGuide.xyz=reflect(dot(h.n,d)<0 ? h.n : -h.n,liveMirrorNormal);
        }
#endif
#ifdef RT_VOLUME
        // No material textures or BSDF can contribute after the final
        // intersection, except for emission and unlit surfaces.
        if(depth==(dimensions.w & 0xffffffu) && m.kind!=3 && m.kind!=5) break;
#endif
        bool contact=(m.texturePad.y&256)!=0;
        bool geometric=(m.texturePad.y&512)!=0 && h.quadIndex!=0xffffffffu;
        uint walkLimit=(m.texturePad.x>>8)&511u;
        uint sigmaUm=m.texturePad.x>>17;
        bool useUvAxes=(m.reduced&0x80000000u)!=0;
        uint crossSigma=(m.reduced>>16)&32767u;
        uint turnDegrees=(m.reduced>>8)&255u;
        bool followFrame=(m.reduced&2u)!=0;
        bool pairedAlbedo=(m.reduced&4u)!=0 && m.textureLayer!=0;
        bool surfaceOptics=(m.texturePad.x&128u)!=0;
        if((m.texturePad.x&127u)==2u) m.reduced&=1u;
        m.texturePad.x&=127u;
        bool singleSidedCloth=(m.texturePad.y&1024u)!=0;
        uint clothBase=(m.texturePad.y>>11)*2048u;
        m.texturePad.y&=255;
        float3 warp=0,weft=0,threadSlope=0; float coverage=1;
        uint roomStyle=m.texturePad.y;
        if(roomStyle==18) m.texturePad.y=15;
        if(roomStyle==19) m.texturePad.y=0;
        if(roomStyle==16 || roomStyle==20) m.texturePad.y=8;
        if(roomStyle==17) m.texturePad.y=3;
        if(m.texturePad.y==11 || m.texturePad.y>=12) {
            uint style=m.texturePad.y;
            m.texturePad.y=6;
            if(h.quadIndex!=0xffffffffu) {
                Quad cloth=quads[h.quadIndex];
                float det=cloth.uvU.x*cloth.uvV.y-cloth.uvU.y*cloth.uvV.x;
                float3 t=cloth.u*cloth.uvV.y-cloth.v*cloth.uvU.y;
                t-=h.n*dot(h.n,t);
                if(abs(det)>1e-12 && dot(t,t)>1e-20) {
                    warp=normalize(t);
                    m.texturePad.y=style==11 ? 9 : style;
                    float3 du=cloth.u*cloth.uvV.y-cloth.v*cloth.uvU.y;
                    float3 dv=cloth.v*cloth.uvU.x-cloth.u*cloth.uvV.x;
                    weft=dv;
                    coverage=.80;
                    float area=length(cross(cloth.u,cloth.v));
#ifdef RT_CHECKER
                    float footprint=coneRadius+h.t*coneSpread;
#else
                    float footprint=h.t*lens.x/dimensions.x;
#endif
                    float freq=192*footprint*max(length(dv)*abs(m.uvScale.x),
                                                length(du)*abs(m.uvScale.y))/max(area,1e-15);
                    float gain=freq<1.5 ? .16*exp(-6*freq*freq) : 0;
                    m.alpha=sqrt(min(1.,m.alpha*m.alpha+.5*(.16*.16-gain*gain)));
                    if(gain>0) {
                        float2 phase=384*PI*(h.uv*m.uvScale+m.uvOffset);
                        coverage+=1.25*gain*cos(phase.x)*cos(phase.y);
                        float3 tx=det<0 ? -warp : warp;
                        float3 ty=normalize(cross(h.n,tx));
                        if(dot(ty,dv)*det<0) ty=-ty;
                        threadSlope=(tx*(cos(phase.x)*sin(phase.y))+ty*(sin(phase.x)*cos(phase.y)))*gain;
                    }
                }
            }
        }
#if defined(RT_STOCHASTIC_ALBEDO) && defined(RT_STOCHASTIC_NORMAL)
        float2 sharedTextureSample=0;
        bool hasSharedTextureSample=m.kind!=3 && h.quadIndex!=0xffffffffu &&
            (m.kind==0 || (m.kind==4 && m.textureLayer!=0));
        if(hasSharedTextureSample) sharedTextureSample=float2(random(rng),random(rng));
#endif
#ifdef RT_CHECKER
        uint detailCode=(control.y&2047u)>1025u ? (control.y&2047u)-1025u : 0u;
        bool cheapDiffuse=depth>=3u && !delta && m.kind==0u && m.texturePad.x==0u;
        coneRadius+=h.t*coneSpread;
        float normalVariance=smoothNormalVariance(h,p,coneRadius);
        bool skipNeutral=false;
#ifndef RT_STOCHASTIC_NORMAL
        skipNeutral=(detailCode&16u)!=0u && m.kind==0u;
#endif
        if(m.kind!=3 && h.quadIndex!=0xffffffffu && !skipNeutral && !(cheapDiffuse && (detailCode&4u)!=0u)) {
            Quad nq=quads[h.quadIndex];
            float det=nq.uvU.x*nq.uvV.y-nq.uvU.y*nq.uvV.x;
            if(abs(det)>1e-8) {
                float3 tangent=(nq.u*nq.uvV.y-nq.v*nq.uvU.y)/det;
                float3 derivativeB=(nq.v*nq.uvU.x-nq.u*nq.uvV.x)/det;
                tangent=normalize(tangent-h.n*dot(tangent,h.n));
                float hand=dot(cross(h.n,tangent),derivativeB)<0 ? -1 : 1;
                float3 bitangent=cross(h.n,tangent)*hand;
                float2 materialUv=h.uv*m.uvScale+m.uvOffset;
#ifdef RT_STOCHASTIC_NORMAL
#if defined(RT_STOCHASTIC_ALBEDO)
                float3 local=hasSharedTextureSample ? sampleStochasticNormalShared(materialUv,sharedTextureSample) : sampleStochasticNormal(materialUv,rng);
#else
                float3 local=sampleStochasticNormal(materialUv,rng)*2-1;
#endif
#if defined(RT_STOCHASTIC_ALBEDO)
                local=local*2-1;
#endif
#else
                float3 local=normalTexture.SampleLevel(checkerSampler,materialUv,0).xyz*2-1;
#endif
                normalVariance=clamp(normalVariance+clamp(1-dot(local,local),0,.25),0,.25);
                float localLength2=dot(local,local);
                local=localLength2>1e-12 ? local*rsqrt(localLength2) : float3(0,0,1);
                h.n=normalize(tangent*local.x+bitangent*local.y+h.n*local.z);
            }
        }
        if(m.kind==4 && normalVariance>0) m.alpha=sqrt(min(1,m.alpha*m.alpha+normalVariance));
#endif
#ifdef RT_CHECKER
        float3 localTex=1;
        bool whiteLayer=false;
#ifndef RT_STOCHASTIC_ALBEDO
        whiteLayer=(detailCode&32u)!=0u && m.textureLayer==0;
#endif
        if(!whiteLayer && (m.kind==0 || (m.kind==4 && m.textureLayer!=0))) {
#ifdef RT_LIGHT_MIX
            // The intensity vector carries light coefficients in this variant;
            // do not interpret it as the checker/albedo mode selector.
            float lod=albedoLod(h,m,coneRadius);
            float2 texcoord=h.uv*m.uvScale+m.uvOffset;
#else
            float lod=cheapDiffuse && (detailCode&8u)!=0u && intensity.y<0 ? 1.0 : intensity.y>0 ? checkerLod(p,h.n,d,coneRadius) : intensity.y<0 ? albedoLod(h,m,coneRadius) : 0;
            float2 texcoord=intensity.y<0 ? h.uv*m.uvScale+m.uvOffset : checkerUv(p,h.n);
#endif
#ifdef RT_STOCHASTIC_ALBEDO
#ifdef RT_STOCHASTIC_NORMAL
            if(hasSharedTextureSample) m.color*=sampleStochasticAlbedoShared(texcoord,m.textureLayer,lod,sharedTextureSample,rng);
            else m.color*=sampleStochasticAlbedo(texcoord,m.textureLayer,lod,rng);
#else
            m.color*=sampleStochasticAlbedo(texcoord,m.textureLayer,lod,rng);
#endif
#else
#ifdef RT_CLAS_STF
            // Keep the path random stream unchanged. Sample mapped diffuse hits only.
            if(m.textureLayer!=0 && m.kind==0 && intensity.y<0) {
                uint texRng=rng^(0x9e3779b9u*(depth+1u))^0xb5297a4du;
                localTex=sampleStochasticAlbedo(texcoord,m.textureLayer,lod,texRng);
            } else
#endif
#ifdef RT_WAVE_FILTER
            localTex=waveFiltered(texcoord,m.textureLayer,lod);
#elif defined(RT_COLLAB)
            localTex=pairedFilter(texcoord,m.textureLayer,lod);
#else
            localTex=checkerTexture.SampleLevel(checkerSampler,float3(texcoord,m.textureLayer),lod).rgb;
#endif
            m.color*=localTex;
#endif
        }
#endif
        if(roomStyle==20) {
            float grain=saturate(1.9*m.color.y+.5*m.color.x);
            m.alpha=clamp(m.alpha+.18*(.45-grain),.125,.55);
            m.color=m.color*float3(.85,.96,1.08)*(.90+.10*grain);
        } else if(m.texturePad.y==1 || m.texturePad.y==8) {
            float grain=saturate(1.6*m.color.x-.25);
            m.alpha=clamp(m.alpha+.16*(.55-grain),.14,.55);
            if(m.texturePad.y==8) m.alpha=max(.125,m.alpha*.72);
            m.color=m.color*float3(.85,.96,1.08)*(.90+.10*grain);
        } else if(m.texturePad.y==2 || m.texturePad.y==3 || m.texturePad.y==6 || m.texturePad.y==9 || m.texturePad.y>=12) {
            bool linen=m.texturePad.y!=3;
            float u=p.x+.73*p.y, v=p.z+.51*p.y;
            float a=linen ? 120*u+2*sin(31*v)+sin(19*u+18*v) : 630*u+3*sin(117*v);
            float b=linen ? 173*v+sin(34*u) : 572*v+2*sin(99*u);
            float relief=sin(a)*sin(b);
            float3 bump=float3(cos(a)*sin(b),.4*relief,cos(b)*sin(a));
            h.n=normalize(h.n+bump*(linen?.085:.026)+threadSlope);
            float variation=linen ? .97+.03*relief : .988+.012*sin(19*u+sin(22*v))*cos(17*v)+.008*relief;
            m.color=m.color*((m.texturePad.y==6 || m.texturePad.y==9 || m.texturePad.y>=12) ? .985+.015*relief : variation);
        } else if(m.texturePad.y==4) {
            float comb=sin(131*p.x+4*sin(12*p.z));
            h.n=normalize(h.n+float3(.13+.07*comb,0,.025*cos(213*p.z)));
            m.color=m.color*(2.1+.32*comb);
        }
#ifdef RT_DENOISE_AOV
        if(depth==1) {
            bins[2]+=dot(h.n,d)<0 ? h.n : -h.n;
            if(m.kind!=3 && m.kind!=5) bins[1]+=m.color;
        }
#endif
#ifdef RT_RIS_SPATIAL
        // History needs only the first diffuse reservoir.
        if(temporal.y==1 && depth==1 && m.kind!=0) return 0;
#endif
        if(m.kind==3) {
#ifdef RT_LIGHT_LINK
            // At non-delta surfaces NEE is the sole direct-light estimator.
            // Delta continuations and camera-visible emitters remain visible.
            if(depth>1 && !delta) break;
#endif
            if(dot(h.n,-d)>0) {
#ifdef RT_DENOISE_AOV
                if(depth==1) bins[3]+=emitterRadiance(quads[h.quadIndex],-d);
#endif
                float lightCount=1.0;
#ifdef RT_MARS109
                if(depth==2u) lightCount=float(RT_MARS109);
#endif
                float w=delta ? 1 : areaMis130(previousPdf,lightCount*MIS_LIGHT_DENSITY(lightPdf(h.quadIndex,previous,p,h.n,previousN)));
#ifdef RT_CAST
                if(depth>1) w*=movingExposure(o,p);
#endif
#ifdef RT_TRANSPORT_POLICY
                if(bsdfOnly) w=1;
#endif
#ifdef RT_LIGHT_MIX
                uint lightIndex=quads[h.quadIndex].pad0&0x7fffffffu;
                if(lightIndex>0 && lightIndex<=control.w) {
                    float3 c=beta*emitterRadiance(quads[h.quadIndex],-d)*w;
                    accumulateLightMix(lightIndex-1,pixelIndex,c);
                    bins[0]+=c;
                    result+=transportValue(depth,c,bins);
                }
#else
                if(control.z & 8u) {
                    [unroll] for(uint l=0;l<4;l++) if(l<control.w) {
                        if(lights[l]==h.quadIndex) {
                            float3 c=beta*w;
                            bins[groups[l]]+=c;
                            result+=transportValue(depth,c*intensity[l],bins);
                        }
                    }
                } else {
#ifdef RT_SPECTRAL_PAIR
                    float3 emission=beta*emitterRadiance(quads[h.quadIndex],-d)*w;
                    result+=transportValue(depth,emission*response.first,bins);
                    secondResult+=emission*response.second;
#else
                    float3 emitted=beta*emitterRadiance(quads[h.quadIndex],-d)*w;
                    result+=transportValue(depth,emitted,bins,1+(quads[h.quadIndex].pad0&0x7fffffffu));
#ifdef RT_SPECTRAL_DEPTHS
                    addTail(bins,emitted,depth);
#endif
#endif
                }
#endif
                if(m.texturePad.y==10 && depth<(dimensions.w & 0xffffffu)) {
                    float mu=-dot(h.n,d), f=paneFresnel(mu);
                    if(random(rng)<.5*(1-f)) p+=(d+h.n*mu)*(.012*rsqrt(1.25+mu*mu));
                    beta*=2*f/(1+f);
                    d=reflect(d,h.n);
                    o=offsetPoint(p,h.n,d);
                    delta=true;
                    ++counts.w;
                    continue;
                }
            }
            break;
        }
        if(m.kind==5) {
            float3 color=m.color;
#ifdef RT_CHECKER
#ifdef RT_LIGHT_MIX
            if(true) {
#else
            if(intensity.y<0) {
#endif
#ifdef RT_STOCHASTIC_ALBEDO
                color*=sampleStochasticAlbedo(h.uv*m.uvScale+m.uvOffset,m.textureLayer,albedoLod(h,m,coneRadius),rng);
#else
                color*=checkerTexture.SampleLevel(checkerSampler,float3(h.uv*m.uvScale+m.uvOffset,m.textureLayer),albedoLod(h,m,coneRadius)).rgb;
#endif
            }
#endif
            float3 unlit=beta*color;
#ifdef RT_LIGHT_MIX
            bins[2]+=unlit;
#endif
            result+=transportValue(depth,unlit,bins,1);
            break;
        }
#ifdef RT_SPECTRAL_DEPTHS
        // A shorter path stops before direct lighting at this surface.
        // Emitter hits at the requested depth must still be included.
        if(!spectralTails()) {
            [unroll] for(uint t=0;t<4;++t) if(depth==cutoffs[t]) bins[t]+=result;
        }
        lastRecorded=depth;
#endif
        if(depth==(dimensions.w & 0xffffffu)) break;
        if(roomStyle==16 || roomStyle==17) m.texturePad.y=roomStyle;
        // Keep the RNG draw conditional even on shader models without short circuiting.
        if(roomStyle==19) {
            if(random(rng)<.28) {
                d=reflect(d,h.n);
                m.kind=0;
                m.color*=float3(.82,.96,.55);
            }
        }
        float3 localPoint=p;
        uint entryFace=h.quadIndex;
        // Surface fallback to isotropic shading does not disable transport.
        bool shell=roomStyle==15 || roomStyle==18;
        if((roomStyle==14 || shell) && h.quadIndex!=0xffffffffu) {
            float draw=random(rng);
            if(draw<.32) {
                Quad face=quads[h.quadIndex];
                float3 ng=normalize(cross(face.u,face.v)), t=normalize(face.u);
                float phi=2*PI*random(rng);
                float sigma=sigmaUm==0 ? .002 : float(sigmaUm)/1000000.;
                bool yarnAxes=m.texturePad.y!=6;
                if(!yarnAxes && crossSigma!=0) {
                    float a=float(sigmaUm==0 ? 2000u : sigmaUm), b=float(crossSigma);
                    sigma=sqrt(.5*(a*a+b*b))/1000000.;
                }
                float radius=sigma*sqrt(-2*log(max(1e-7,1-draw/.32)));
                float aspect=1;
                if(yarnAxes && crossSigma!=0) {
                    float3 du=face.u*face.uvV.y-face.v*face.uvU.y;
                    if(dot(du,du)>1e-20) {
                        t=normalize(du);
                        aspect=float(crossSigma)/float(sigmaUm==0 ? 2000u : sigmaUm);
                    }
                }
                float3 across=cross(ng,t);
                if(yarnAxes && useUvAxes) {
                    float3 dv=face.v*face.uvU.x-face.u*face.uvV.x;
                    if(dot(dv,dv)>1e-20) across=normalize(dv);
                }
                float3 entry=p+radius*(t*cos(phi)+across*(sin(phi)*aspect));
                float3 q=entry-face.p;
                float area=dot(cross(face.u,face.v),ng);
                float u=dot(cross(q,face.v),ng), v=dot(cross(face.u,q),ng);
                if(u>=0 && v>=0 && u<=area && v<=area &&
                   (face.pad1==0 || u+v<=area)) p=entry;
                else if(roomStyle==18 && face.pad1!=0) {
                    float3 finalN,finalT;
                    walkCloth(p,entryFace,entry,walkLimit==0 ? 48u : walkLimit,ng,turnDegrees,
                              followFrame,t,finalN,finalT);
                    if(followFrame && entryFace!=h.quadIndex) {
                        h.n=normalize(clothRotate(h.n,ng,t,finalN,finalT));
                        d=normalize(clothRotate(d,ng,t,finalN,finalT));
                        warp=clothRotate(warp,ng,t,finalN,finalT);
                        weft=clothRotate(weft,ng,t,finalN,finalT);
                    }
                }
                else if(shell && face.pad1!=0) {
                    float3 start=entry+ng*.002;
                    ++counts.w;
                    Hit nearby=intersect(start,-ng,1e-6,.004,false);
                    if(nearby.found && nearby.material==h.material && nearby.quadIndex!=0xffffffffu &&
                       nearby.quadIndex!=h.quadIndex) {
                        Quad other=quads[nearby.quadIndex];
                        uint common=0;
                        [unroll] for(uint i=0;i<3;i++) {
                            float3 va=face.p+(i==0 ? 0 : i==1 ? face.u : face.v);
                            [unroll] for(uint j=0;j<3;j++) {
                                float3 vb=other.p+(j==0 ? 0 : j==1 ? other.u : other.v);
                                common+=dot(va-vb,va-vb)<4e-12 ? 1u : 0u;
                            }
                        }
                        if(other.pad1!=0 && common==2 && dot(normalize(cross(other.u,other.v)),ng)>.8 &&
                           sameClothObject(clothBase,h.quadIndex,nearby.quadIndex)) {
                            p=start-ng*nearby.t;
                            entryFace=nearby.quadIndex;
                        }
                    }
                }
            } else if(shell && draw<.56 && !singleSidedCloth) {
                Quad face=quads[h.quadIndex];
                float3 ng=normalize(cross(face.u,face.v));
                float limitT=min(.03,-log(max(1e-7,(draw-.32)/.24))/200);
                uint record=clothRecord(clothBase,h.quadIndex);
                uint minMM=record&31u;
                if(dot(ng,d)<0 && limitT>.00002 && limitT>=float(minMM)*.001) {
                    ++counts.w;
                    Hit back=intersect(p,-ng,.00002,limitT,false);
                    if(back.found && back.material==h.material && back.quadIndex!=0xffffffffu) {
                        Quad other=quads[back.quadIndex];
                        if(dot(normalize(cross(other.u,other.v)),ng)<-.8 &&
                           (record>>5)==(clothRecord(clothBase,back.quadIndex)>>5)) {
                            p-=ng*back.t; h.n=back.n; entryFace=back.quadIndex;
                            d=reflect(d,ng);
                        }
                    }
                }
            }
        }
#if defined(RT_CHECKER) && !defined(RT_STOCHASTIC_ALBEDO) && !defined(RT_LOCAL_CLOTH)
        if(roomStyle==18 && pairedAlbedo && any(p!=localPoint)) {
            Quad dst=quads[entryFace];
            float3 normal=cross(dst.u,dst.v), q=p-dst.p;
            float det=dot(normal,normal);
            if(det>1e-30) {
                float2 ab=float2(dot(cross(q,dst.v),normal),dot(cross(dst.u,q),normal))/det;
                float2 uv=(dst.uv0+ab.x*dst.uvU+ab.y*dst.uvV)*m.uvScale+m.uvOffset;
                Hit remoteHit=h;
                remoteHit.quadIndex=entryFace;
                float3 remote=checkerTexture.SampleLevel(checkerSampler,float3(uv,m.textureLayer),
                                                         albedoLod(remoteHit,m,coneRadius)).rgb;
                m.color*=sqrt(max(remote,0))/sqrt(max(localTex,1e-30));
            }
        }
#endif
#ifdef RT_SPECTRAL
        if(m.spectralColumn!=0xffffffffu) {
#ifdef RT_SPECTRAL_PAIR
            response=spectralPairs[1+spectralState+m.spectralColumn];
            spectralState=response.next;
            m.color=1;
#else
            SpectralStep transition=spectralSteps[spectralState+m.spectralColumn];
            m.color=transition.ratio;
            spectralState=transition.next;
#endif
        }
#endif
        bool front=dot(d,h.n)<0;
        float3 n=front ? h.n : -h.n;
        if(geometric) {
            Quad face=quads[entryFace];
            float3 ng=normalize(cross(face.u,face.v));
            h.n=dot(ng,d)<0 ? ng : -ng;
            if(dot(n,h.n)<=0) n=h.n;
        }
        if(dot(warp,warp)>0) {
            warp=warp-n*dot(n,warp);
            weft=weft-n*dot(n,weft);
            if(dot(warp,warp)>1e-20 && dot(weft,weft)>1e-20) {
                warp=normalize(warp);
                weft=normalize(weft);
            } else m.texturePad.y=6;
        }
        if(surfaceOptics) {
            if(dot(warp,warp)<1e-16 && h.quadIndex!=0xffffffffu) {
                Quad face=quads[h.quadIndex];
                warp=face.u*face.uvV.y-face.v*face.uvU.y;
            }
            warp=sfAxis(n,warp);
            if(m.texturePad.x==2u) {
#ifdef RT_CHECKER
                float radius=coneRadius+h.t*coneSpread;
#else
                float radius=h.t*lens.x/dimensions.x;
#endif
                float3 bump=sfClothNormal(n,warp,h.uv.x*m.uvScale.x,h.uv.y*m.uvScale.y,radius);
                if(dot(bump,d)<0 && dot(bump,h.n)>0) n=bump;
                warp=sfAxis(n,warp);
                m.texturePad.x=3u;
            } else m.texturePad.y=22u;
        }
        if(depth==1 && contact) {
            uint contactRng=hash(rng^0x94318e71u);
            float u=random(contactRng), v=random(contactRng);
            float3 dir=cosineSample(n,u,v);
            Hit occ=intersect(offsetPoint(p,h.n,dir),dir,1e-6,.04,false);
            ++counts.x;
            if(occ.found) beta*=1-.42*pow(saturate(1-occ.t/.04),2);
        }
        // GGX, separable Smith and unit Fresnel, cosine proposal.
        bool terminal=(control.z & 67108864u) && m.kind==0 && depth+1==(dimensions.w & 0xffffffu);
        if(depth==1 && splitFilter) {
            if(sampleId==0) {
                frameGuide.xyz=n;
                // Negative roughness tags a jittered weave in the private guide.
                float r=m.kind==4 ? sqrt(saturate(m.alpha)) : (glossyPath ? 0 : 1);
                frameSurface=float4(max(m.color,0),m.texturePad.x==3u ? -max(r,0.001) : r);
            }
            primaryLobe=(m.kind==1 || m.kind==2 || (m.kind==4 && (m.texturePad.x==0 || m.texturePad.x==5u) && m.texturePad.y!=22u)) ? 1 : 0;
        }
        if(depth==1 && (dimensions.w >> 24)>=6u) {
            if(m.kind==1 || m.kind==2) primaryLobe=2;
            else if(m.kind==4 && (m.texturePad.x==0 || m.texturePad.x==5u)) primaryLobe=1;
            else if(any(p!=localPoint)) primaryLobe=4;
        }
#ifdef RT_INDIRECT_TAIL
        if(depth==1) tailDiffuse=m.kind==0;
#endif
        bool rough=m.kind==4;
#ifdef RT_RIS_SPATIAL
        if(depth==1 && m.kind==0) {
            SpatialRecord rec=(SpatialRecord)0;
            rec.pointValid=float4(p,float(h.instance+1));
            rec.normalTarget=float4(n,0);
            rec.albedoSum=float4(m.color,0);
            rec.ids=uint4(0,temporal.w,h.material,h.primitive);
            spatialRecords[pixelIndex]=rec;
        }
#endif
        float mixWeight=rough ? m.ior : 0; // GGX uses the glass IOR slot.
        if(mixWeight<0) mixWeight=lightingMix(p,d,n,m.alpha);
        if(rough) m.kind=0;
#ifdef RT_ENV_NEE
        previousEnvironmentNee=false;
        if(m.kind==0) {
            float3 envDirection=sampleEnvironment(environmentRng);
            float cs=max(0.,dot(n,envDirection));
            float envPdf=environmentPdf(envDirection);
            if(cs>0 && envPdf>0 && (!geometric || dot(h.n,envDirection)>0)) {
                float bsdfPdf=proposalPdf(m.alpha,mixWeight,n,d,envDirection);
                float3 shadowOrigin=offsetPoint(p,h.n,envDirection);
                ++counts.x;
                if(!intersect(shadowOrigin,envDirection,1e-6,1e30,true).found) {
                    float3 tint=rough ? layeredTint(depth,m,n,d,envDirection,warp,weft,coverage) : m.color;
                    if(geometric) tint=tint*horizonMask(h.n,n,envDirection);
                    float3 environment=beta*tint*environmentRadiance(envDirection)*(cs/(PI*envPdf))*powerWeight(envPdf,bsdfPdf);
                    result+=transportValue(depth+1,environment,bins);
#ifdef RT_LIGHT_MIX
                    bins[1]+=environment;
#endif
                }
            }
            previousEnvironmentNee=true;
        }
#endif
#ifdef RT_TRANSPORT_POLICY
        // Choose the proposal before drawing any samples. A skipped light
        // proposal must also disappear from the reverse MIS denominator.
        bsdfOnly=false;
        if(rough && m.alpha<0.16 && (m.texturePad.x==0 || m.texturePad.x==5u) && control.w>0 && !terminal &&
           depth+1u<(dimensions.w&0xffffffu)) {
            mixWeight=1;
            Quad lamp=quads[lights[0]];
            float3 to=lamp.p+emitterOffset(lamp)-p;
            float r2=max(1e-10,dot(to,to));
            float3 axis=to*rsqrt(r2);
            float omega=max(0.,-dot(emitterAreaVector(lamp),axis))/r2;
            bsdfOnly=control.w==1 && omega>4*m.alpha*m.alpha &&
                dot(reflect(d,n),axis)>0.98;
        }
        if(!bsdfOnly && m.kind==0 && control.w>0) {
#else
        if(m.kind==0 && control.w>0) {
#endif
#ifdef RT_MARS109
            uint marsCount=depth==1u ? RT_MARS109 : 1u;
            uint marsRng=hash(rng^0x67165badu), resumeRng=rng;
            [loop] for(uint marsIndex=0; marsIndex<marsCount; ++marsIndex) {
#else
            const uint marsCount=1u;
#endif
            float probability;
            float lightU=drawPath(rng,depth,0,sampleId,pixelKey);
#ifdef RT_MARS109
            if(marsIndex!=0u) lightU=random(marsRng);
#endif
            uint li=min(uint(lightU*control.w),control.w-1); // uniform temporal path
            uint qi=selectEmitter(p,n,0xffffffffu,lightU,probability);
            Quad q=quads[qi];
            float a=drawPath(rng,depth,1,sampleId,pixelKey), b=drawPath(rng,depth,2,sampleId,pixelKey);
#ifdef RT_NILE_ALL
            float2 emitterUV=nileBounce(sampleId,2u*(depth-1u),pixelKey^hash(qi));
            a=emitterUV.x; b=emitterUV.y;
#endif
#ifdef RT_MARS109
            if(marsIndex!=0u) { a=random(marsRng); b=random(marsRng); }
            else resumeRng=rng;
#endif
#ifdef RT_ROSEN106
            if(!triangleEmitter(q)) {
                float2 uv106=float2(a,b);
                probability*=warp106(guide106(q.p-p,q.u,q.v),uv106);
                a=uv106.x; b=uv106.y;
            }
#endif
            float3 lp=sampleEmitter(q,a,b), v=lp-p;
#ifdef RT_ALPHA_CUTOUT
            // Emission sampling must use the same cutout as an intersected
            // emitter. Rejecting a transparent proposal is unbiased because
            // the proposal PDF remains that of the full face.
            float2 emitterCoord=float2(a,b);
            if(triangleEmitter(q)) { float r=sqrt(a); emitterCoord=float2(r*(1-b),r*b); }
            Material emitterMaterial=materials[q.material];
            float2 emitterUv=(q.uv0+emitterCoord.x*q.uvU+emitterCoord.y*q.uvV)*emitterMaterial.uvScale+emitterMaterial.uvOffset;
#ifdef RT_CHECKER
            bool emitterOpaque=alphaTexture.SampleLevel(checkerSampler,emitterUv,0).r>=.35;
#else
            bool emitterOpaque=checkerTexture.SampleLevel(checkerSampler,emitterUv,0).r>=.35;
#endif
#else
            bool emitterOpaque=true;
#endif
#ifdef RT_RIS
            // Independent weighted reservoir over area-light proposals.
            // The target is the luminance of the unoccluded MIS contribution
            // including the proposal correction. Visibility is evaluated once.
            float risScale=1;
#ifdef RT_RIS_SPATIAL
            float recordSum=0,recordWeight=0;
#endif
            if(temporal.w>1
#ifdef RT_RIS_SPATIAL
                || temporal.w==1
#endif
              ) {
                uint risRng=hash(rng^0x6a09e667u);
                float sum=0,selectedWeight=0;
                uint selectedQi=qi;
                float selectedProbability=probability;
                float3 selectedPoint=lp;
                [loop] for(uint k=0;k<temporal.w;++k) {
                    uint cq=qi;
                    float cp=probability;
                    float3 cpnt=lp;
                    if(k!=0) {
                        cq=selectEmitter(p,n,0xffffffffu,random(risRng),cp);
                        Quad light=quads[cq];
                        float u=random(risRng),v2=random(risRng);
                        cpnt=sampleEmitter(light,u,v2);
                    }
                    Quad light=quads[cq];
                    float3 deltaP=cpnt-p;
                    float dist2=dot(deltaP,deltaP),weight=0;
                    if(dist2>0 && cp>0) {
                        float3 dir=deltaP*rsqrt(dist2);
                        float cs=max(0.,dot(n,dir));
                        float projected=max(0.,dot(emitterAreaVector(light),-dir));
                        if(cs>0 && projected>0 && (!geometric || dot(h.n,dir)>0)) {
                            float pl=cp*dist2/projected;
                            float pdf=terminal ? 0 : proposalPdf(m.alpha,mixWeight,n,d,dir);
                            float3 tint=rough ? layeredTint(depth,m,n,d,dir,warp,weft,coverage) : m.color;
                            if(geometric) tint=tint*horizonMask(h.n,n,dir);
                            float3 contribution=beta*tint*emitterRadiance(light,-dir)*
                                DIRECT_TERM(pl,pdf,areaMis130(MIS_LIGHT_DENSITY(pl)*marsCount,pdf));
                            weight=dot(contribution,float3(.2126,.7152,.0722));
                            if(!isfinite(weight) || weight<0) weight=0;
                        }
                    }
                    sum+=weight;
                    float selectU=weight>0 ? random(risRng) : 0;
                    if(weight>0 && (selectedWeight==0 || selectU*sum<weight)) {
                        selectedWeight=weight; selectedQi=cq;
                        selectedProbability=cp; selectedPoint=cpnt;
                    }
                }
                qi=selectedQi; probability=selectedProbability;
                q=quads[qi]; lp=selectedPoint; v=lp-p;
                if(selectedWeight>0) risScale=sum/(float(temporal.w)*selectedWeight);
                else { v=0; risScale=0; }
#ifdef RT_RIS_SPATIAL
                recordSum=sum; recordWeight=selectedWeight;
#endif
            }
#ifdef RT_RIS_SPATIAL
            if(depth==1 && !rough && recordWeight>0) {
                spatialRecords[pixelIndex].normalTarget.w=recordWeight;
                spatialRecords[pixelIndex].albedoSum.w=recordSum;
                spatialRecords[pixelIndex].samplePoint=float4(lp,0);
                spatialRecords[pixelIndex].ids.x=qi;
            }
            if(depth==1 && temporal.y==1) return 0;
#endif
#endif
            float d2=dot(v,v);
#ifdef RT_LIGHT_LINK
            bool linkedReceiver=receivesLight(qi,h.primitive);
#else
            bool linkedReceiver=true;
#endif
#ifdef RT_ROOM_CONNECTIONS
            // Draw first, keeping the BSDF sequence unchanged on rejected connections.
            linkedReceiver=linkedReceiver && (h.blocked&(1u<<li))==0;
#endif
            if(linkedReceiver && emitterOpaque && d2>0) {
                float3 wi=v*rsqrt(d2);
                float cs=max(0.0,dot(n,wi));
                if(geometric && dot(h.n,wi)<=0) cs=0;
#ifdef RT_DAG
                float projected=auto_area(emitterAreaVector(q),-wi);
#elif RT_FORMULA & 1
                float projected=dot(emitterAreaVector(q),-wi);
#else
                float cl=max(0.0,dot(normalize(cross(q.u,q.v)),-wi));
                float projected=length(emitterAreaVector(q))*cl;
#endif
                float pdf=terminal ? 0 : proposalPdf(m.alpha,mixWeight,n,d,wi);
#ifdef RT_LIGHT_LINK
                // NEE-only direct lighting avoids mismatched visibility PDFs
                // when selected blockers are invisible only to shadow rays.
                pdf=0;
#endif
                float3 tint=rough ? layeredTint(depth,m,n,d,wi,warp,weft,coverage) : m.color;
                if(geometric) tint=tint*horizonMask(h.n,n,wi);
#ifdef RT_MARS109
                tint/=float(marsCount);
#endif
                bool contributes=cs>0 && projected>0;
                bool skip=false;
                if(contributes && lens.z>0) {
                    float pl=probability*d2/projected;
                    float w=areaMis130(MIS_LIGHT_DENSITY(pl)*marsCount,pdf);
                    float3 boundColor=beta*tint*emitterRadiance(q,-wi)*DIRECT_TERM(pl,pdf,w);
                    float bound=max(boundColor.x,max(boundColor.y,boundColor.z));
                    if(bound<=remaining) {
                        skip=true; ++counts.z; omitted+=bound;
                        if(control.z & 64u) remaining-=bound;
                    }
                }
                if(!contributes && (control.z & 1u)==0) ++counts.y;
                if(!skip && (contributes || (control.z & 1u)!=0)) {
                    if(contributes) {
                    float pl=probability*d2/projected;
                    float pb=pdf, w=areaMis130(MIS_LIGHT_DENSITY(pl)*marsCount,pb);
                    float3 so=offsetPoint(p,h.n,wi), sd=lp-so;
                    float dist=length(sd);
                    if(dist>2e-5) {
                        float3 unitValue=beta*tint*DIRECT_TERM(pl,pdf,w);
                        // Only exact zero path/material factors guarantee a zero finite-light contribution.
                        bool zeroDirect=all(beta==0.0) || all(tint==0.0) ||
                                        ((control.y&0x00800000u)!=0 && all((beta==0.0) | (tint==0.0))) ||
                                        (q.pad0&0x80000000u)!=0;
                        float qKeep=1;
                        if(lens.w!=0) {
                            float3 candidate=unitValue;
                            if(control.y&0x40000000u) {
                                // A cheap proxy avoids sampling the window panorama before
                                // visibility. Always use the true emitter on surviving rays.
                                candidate*=materials[q.material].color;
                            } else if(control.z & 8u) candidate*=intensity[li];
                            else candidate=beta*tint*emitterRadiance(q,-wi)*DIRECT_TERM(pl,pdf,w);
                            float peak=max(candidate.x,max(candidate.y,candidate.z));
                            // provable-skips 337. Distance models traversal
                            // cost, not visibility. Quantize survival upward and
                            // divide by that same probability after the trace.
                            if(control.y&0x40000000u)
                                peak=max(lens.w/16,peak*rsqrt(1+min(dist,8.)*.5));
                            if(lens.w<0) {
                                qKeep=max(1.0,ceil(saturate(peak/(-lens.w))*8388608.0))/8388608.0;
                                shadowRng=shadowShift(sampleId,depth,pixelKey)<<9;
                            } else {
                                qKeep=max(1.0,ceil(saturate(peak/lens.w)*16777216.0))/16777216.0;
                                if(control.y&0x08000000u) {
                                    // Same scramble within the tile, one stratum per sample.
                                    // Key by depth, never by the number of earlier shadow hits.
                                    uint scramble=hash(samplingTile(pixelIndex)^hash(control.x+0x91a2837du)^hash(depth));
                                    shadowRng=reversebits(sampleId)^scramble;
                                } else shadowRng=hash(shadowRng+0x9e3779b9u);
                            }
                        }
                        if(float(shadowRng>>8)<qKeep*16777216.0) {
                            bool certified=false,visible=true;
#ifdef RT_RAY_STAGE
                            float3 staged=0;
                            bool stagedReady=false;
#endif
                            // Finite visibility cannot change an exact-zero direct contribution.
#ifdef RT_ROOM_CONNECTIONS
                            if(crossesShade(li,so,lp)) visible=false;
                            else
#endif
                            if(zeroDirect) ++counts.y;
                            else {
#ifdef RT_ABLATE_NO_SHADOW_TRAVERSAL
                                // Stage ablation only: keep every sampled direct-light contribution.
                                // This biased image must not be used for quality comparisons.
#else
                                [branch] if(control.z & 33554432u) certified=clearSegment(so,lp,dist);
                                [branch] if(!certified || groups.y!=0) {
                                    ++counts.x;
#ifdef RT_LIGHT_LINK
                                    visible=!intersectLinked(so,sd/dist,1e-6,dist-2e-5,true,linkRecords[qi].lightBit).found;
#else
#ifdef RT_OPAQUE_WITNESS
                                    bool reuse=depth==1 && useOpaqueWitness();
                                    [branch] if(reuse && primaryBlocker!=0xffffffffu) {
                                        visible=!cachedShadow(primaryBlocker,so,sd/dist,dist);
#ifndef RT_ONE_WITNESS
                                        [branch] if(visible && backupBlocker!=0xffffffffu)
                                            visible=!cachedShadow(backupBlocker,so,sd/dist,dist);
#endif
                                    }
                                    uint mapSlot=0, mapPass=temporal.z&65535u;
                                    bool mapped=reuse && (control.y&0x8000u)!=0 && mapPass>0;
                                    [branch] if(mapped && visible) {
                                        uint area=dimensions.x*dimensions.y;
                                        mapSlot=11u+area+shadowCell(-sd/dist,qi,area);
                                        if(mapPass>1) {
                                            uint record=counters[mapSlot];
                                            if(record<mapDepth(dist))
                                                visible=!cachedShadow(record&0xffffffu,so,sd/dist,dist);
                                        }
                                    }
                                    [branch] if(visible) {
                                        Hit occluder=intersect(so,sd/dist,1e-6,dist-2e-5,true);
                                        visible=!occluder.found;
                                        if(mapped && mapPass==1 && !visible && occluder.quadIndex<0x1000000u)
                                            InterlockedMin(counters[mapSlot],mapDepth(dist-occluder.t)|occluder.quadIndex);
                                        if(reuse && !visible) {
                                            if((control.y&0x00100000u)!=0 && primaryBlocker!=occluder.quadIndex)
                                                backupBlocker=primaryBlocker;
                                            primaryBlocker=occluder.quadIndex;
                                        }
                                    } else --counts.x;
#else
#ifdef RT_SRDH
                                    bool blocked=false;
                                    [branch] if(hotFace!=0xffffffffu && hotFace!=qi && hotFace!=h.quadIndex) {
                                        Quad candidate=quads[hotFace];
#ifdef RT_PENUMBRA
                                        if(!triangleEmitter(q))
                                            blocked=coversLightSample(so,q.p-so,q.u,q.v,a,b,candidate.p,candidate.u,candidate.v);
                                        if(!blocked)
#endif
                                        blocked=projectedInside(so,sd,candidate.p,candidate.u,candidate.v);
                                    }
#ifdef RT_DUAL_FACE
                                    uint accepted=hotFace;
                                    [branch] if(!blocked && secondFace!=0xffffffffu && secondFace!=qi && secondFace!=h.quadIndex) {
                                        Quad otherFace=quads[secondFace];
                                        blocked=projectedInside(so,sd,otherFace.p,otherFace.u,otherFace.v);
                                        accepted=secondFace;
                                    }
                                    if(blocked) {
                                        observeFace(accepted);
#else
                                    if(blocked) {
                                        observeFace(hotFace);
#endif
                                        visible=false;
                                        --counts.x;
                                    } else
#endif
#if defined(RT_RAY_STAGE) || defined(RT_RAY_PACK)
                                    {
                                        float3 rayO=so,rayD=sd/dist;
                                        float rayMax=dist-2e-5;
#ifdef RT_RAY_PACK
                                        uint peer=packetPeer(rayD);
                                        rayO=WaveReadLaneAt(rayO,peer);
                                        rayD=WaveReadLaneAt(rayD,peer);
                                        rayMax=WaveReadLaneAt(rayMax,peer);
#endif
#ifdef RT_CLAS_TRIANGLES
                                        RayDesc r={rayO,1e-6,rayD,rayMax};
                                        RayQuery<RAY_FLAG_FORCE_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES | RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH,0x2> rq;
                                        rq.TraceRayInline(world,RAY_FLAG_NONE,0xff,r);
                                        rq.Proceed();
#ifdef RT_RAY_STAGE
                                        // Independent work before consuming the visibility bit.
                                        staged=beta*tint*emitterRadiance(q,-wi)*DIRECT_TERM(pl,pdf,w)/qKeep;
                                        stagedReady=true;
#endif
                                        visible=rq.CommittedStatus()==COMMITTED_NOTHING;
#else
                                        visible=!intersect(rayO,rayD,1e-6,rayMax,true).found;
#endif
#ifdef RT_RAY_PACK
                                        visible=WaveReadLaneAt(uint(visible),peer)!=0;
#endif
                                    }
#else
                                    visible=!intersect(so,sd/dist,1e-6,dist-2e-5,true).found;
#endif
#endif
#endif
                                    if(certified && !visible) InterlockedOr(counters[5],1u);
                                }
#endif
                            }
                            if(visible) {
#ifdef RT_LIGHT_MIX
                                float3 c=beta*tint*emitterRadiance(q,-wi)*DIRECT_TERM(pl,pdf,w)/qKeep;
                                accumulateLightMix(li,pixelIndex,c);
                                bins[0]+=c;
                                result+=transportValue(depth+1,c,bins,li+2);
#else
                                if(control.z & 8u) {
                                    bins[groups[li]]+=unitValue/qKeep;
                                    result+=transportValue(depth+1,unitValue*(intensity[li]/qKeep),bins);
                                } else {
#ifdef RT_RAY_STAGE
                                    float3 c=stagedReady ? staged : beta*tint*emitterRadiance(q,-wi)*DIRECT_TERM(pl,pdf,w)/qKeep;
#else
                                    float3 c=beta*tint*emitterRadiance(q,-wi)*DIRECT_TERM(pl,pdf,w)/qKeep;
#endif
#ifdef RT_CAST
                                    [branch] if(any(c!=0.0)) c*=movingExposure(so,lp);
#endif
#ifdef RT_VOLUME
                                    c*=attenuation(p,wi,sqrt(d2));
#endif
                                    #ifdef RT_RIS
                                    result+=transportValue(depth+1,c*risScale,bins);
                                    #ifdef RT_RIS_SPATIAL
                                    if(depth==1 && !rough) spatialRecords[pixelIndex].direct=float4(c*risScale,0);
                                    #endif
                                    #elif defined(RT_SPECTRAL_PAIR)
                                    result+=transportValue(depth+1,c*response.first,bins);
                                    secondResult+=c*response.second;
                                    #else
                                    result+=transportValue(depth+1,c,bins,li+2);
                                    #ifdef RT_SPECTRAL_DEPTHS
                                    addTail(bins,c,depth+1);
                                    #endif
                                    #endif
                                }
#endif
                            }
                        }
                    }
                    } else {
                        float3 so=offsetPoint(p,h.n,wi), sd=lp-so;
                        float dist=length(sd);
                        if(dist>2e-5) {
                            ++counts.x; intersect(so,sd/dist,1e-6,dist-2e-5,true);
                        }
                    }
                }
            }
#ifdef RT_MARS109
            }
            rng=resumeRng;
#endif
        }
        if(depth==1) firstLighting=result;
#ifdef RT_LIVE_INDIRECT
        if(depth==1 && m.kind==0 && !rough && m.texturePad.x==0)
           if(beginIndirect(pixelIndex,dimensions.x,dimensions.y,groups.w,result,
              float4(frameGuide.xyz,liveDepth),eye.xyz,forward.xyz,right.xyz,up.xyz,lens.x)) break;
#endif
        bool giDelta=m.kind==1 || m.kind==2;
        bool giGloss=rough && m.texturePad.x==0;
        if(depth==1 && (control.y&0x2000u)!=0 && (m.kind==0 || (giCompactMode() && giDelta)) && h.quadIndex!=0xffffffffu) {
            if((temporal.z&65535u)==0 && sampleId==0) {
                giStats.y=asfloat(h.quadIndex);
                [branch] if(giHasPrior() && (giCompactMode() || (control.y&0x40000u)==0)) {
                    uint area=dimensions.x*dimensions.y, base=7u*area;
                    if(giCompactMode() && (control.y&0x40800u)==0x40000u) base+=3u*area+4u;
                    float3 dv=p-outputImage[base].xyz;
                    uint addr=priorPixel(dv,outputImage[base+1].xyz,outputImage[base+2].xyz,
                        outputImage[base+3].xyz,lens.x,dimensions.x,dimensions.y);
                    [loop] for(uint k=0;addr!=0xffffffffu && k<2u;++k) {
                        uint neighbor=k==0 ? addr : (addr^1u);
                        if(neighbor/dimensions.x!=addr/dimensions.x) continue;
                        uint slot=base+4u+neighbor;
                        float4 old=outputImage[slot];
                        if(asuint(old.w)!=h.quadIndex || (giDelta && !giSameRay(p-old.xyz,dv,d))) continue;
                        float4 endpoint=outputImage[slot+area];
                        float3 link=endpoint.xyz-p;
                        float len2=dot(link,link), radius=3*lens.x/dimensions.x;
                        if(asuint(endpoint.w)!=0 && dot(n,dv)<0 &&
                           dot(p-old.xyz,p-old.xyz)<min(0.000225*len2,radius*radius*dot(dv,dv)) &&
                           (giDelta || dot(n,link)>0) && len2>1e-6) {
                            float len=sqrt(len2), shift=1;
                            if(!giDelta) {
                                Quad sourceFace=quads[asuint(endpoint.w)-1u];
                                float3 sourceN=normalize(cross(sourceFace.u,sourceFace.v));
                                if((up.w==-0.5 || up.w==-0.25) && !giGloss && !giFootprint(endpoint.xyz-old.xyz,link,n,sourceN,
                                    dv,2*lens.x/dimensions.x,float(pixelSpp))) continue;
                                shift=giShift(endpoint.xyz-old.xyz,link,n,sourceN);
                                if(shift==0) continue;
                            }
                            float4 prior=outputImage[slot+2u*area], surfaceRecord=0;
                            if(giCompactMode()) giUnpack(asuint(outputImage[slot+2u*area]),surfaceRecord,prior);
                            float u=float(hash(pixelKey^neighbor^0x7c54d801u)>>8)/16777216.0;
                            float mass=1;
                            float3 estimate=giEstimate(prior,float(pixelSpp));
                            float3 shifted=estimate*shift;
                            float4 record=float4(m.color,dot(n,link/len));
                            if(giCompactMode() && !giDelta) {
                                float oldCos=dot(n,normalize(endpoint.xyz-old.xyz));
                                if(giGloss) {
                                    float jac=shift*oldCos/record.w;
                                    record=giGlossRecord(m,n,d,link/len,mixWeight);
                                    shifted=giGlossMIS(estimate,surfaceRecord,record,jac,mass);
                                } else shifted=giDiffuseMIS(estimate,surfaceRecord,m.color,shift,oldCos,mass);
                            }
                            if(mass==0 || prior.w<=0) continue;
                            if(intersect(offsetPoint(p,h.n,link),link/len,1e-6,len*0.9999,false).found) continue;
                            if(giOffer(giPool,shifted,u)) {
                                giPoint=float4(p,giStats.y);
                                giEnd=endpoint;
                                giSurface=record;
                            }
                            giStats.z+=mass;
                        }
                    }
                }
            }
            if(asuint(giStats.y)==h.quadIndex && giStats.w==0) {
                // A rejected replay must write its fresh moments back.
                if(giCompactMode() && (giDelta || giGloss))
                    reuseGI=giDirectionalReady(giMean,giStats,temporal.z&65535u);
                if(up.w==-0.5 && giCompactMode() && !giDelta && !giGloss)
                    reuseGI=reuseGI || giLinkedReady(giMean,giStats,temporal.z&65535u);
                if(reuseGI) {
                    result+=giReplay(giMean,giStats,giPool);
                    bouncedPath=true;
                    break;
                }
                freshGI=true;
                giStart=p;
            } else giStats.w=1;
        }
        // Freeze a prefix estimate only for pixels that stayed on one
        // diffuse face. Never count a replay as a fresh cache sample.
        if(depth==1 && (control.y&0x10000u)!=0 && m.kind==0 && h.quadIndex!=0xffffffffu) {
            uint frame=temporal.z&65535u;
            if(frame<8u) {
                if(frame==0 && sampleId==0) tailFace=h.quadIndex;
                collectTail=tailFace==h.quadIndex;
            } else if((frame&1u)==0 && asuint(tailHistory.w)==h.quadIndex &&
                      signalY(tailHistory.xyz)<0.15) {
                result+=tailHistory.xyz;
                bouncedPath=true;
                break;
            }
        }
        if(terminal) break;
        // The random offset is independent of the surface used to set the budget.
        // Each pair or quartet has one eligible index. Leave emission, first
        // direct lighting and specular chains at their full sampling rate.
        if(depth==1 && m.kind==0 && (control.y & 0x80000000u)) {
            // Adjacent pixels can share the coin without sharing ray
            // directions. Group on 16x16 tiles to reduce divergent tails.
            uint key=pixelIndex;
            if(control.y&0x20000000u)
                key=samplingTile(pixelIndex);
            uint bits=(control.y&0x10000000u) ? 2u : 1u;
            uint slots=1;
            if(control.y&0x04000000u) {
                // Rotate evenly spaced slots. At silhouettes each sample uses
                // its own material and therefore its own inclusion probability.
                bits=3;
                float y=dot(m.color,float3(.2126,.7152,.0722));
                slots=y<.25 ? 1u : (y<.70 ? 2u : 3u);
            }
            if(control.y&0x02000000u) {
                bits=3;
                slots=lights[control.w+samplingTile(pixelIndex)];
            }
            if(control.y&0x01000000u) {
                bits=3;
                slots=uint(outputImage[dimensions.x*dimensions.y+samplingTile(pixelIndex)].x);
            }
            uint mask=(1u<<bits)-1;
            uint keep=hash(key ^ hash(control.x+0xc581a2bdu) ^ hash(sampleId>>bits)) & mask;
            if(((sampleId*slots-keep)&mask)>=slots) break;
            float probability=float(slots)/float(mask+1);
            beta/=probability;
            etaScale*=probability; // remove this estimator weight from later roulette
        }
        if(depth==((control.z>>27)&3u)) {
            if(sampleId>=pixelSpp/2) break;
            beta*=2;
        }
        float3 wi;
        previous=p; previousN=n; delta=m.kind!=0;
        if(m.kind==0) {
            bool visible=mixWeight==1;
            if(mixWeight>0 && mixWeight<1) visible=drawPath(rng,depth,3,sampleId,pixelKey)<mixWeight;
            float su=drawPath(rng,depth,4,sampleId,pixelKey),sv=drawPath(rng,depth,5,sampleId,pixelKey);
#ifdef RT_NILE_ALL
            float2 scatterUV=nileBounce(sampleId,2u*depth-1u,pixelKey);
            su=scatterUV.x; sv=scatterUV.y;
#endif
            if(depth==1 && (control.y&0x00400000u)!=0 && pixelSpp==4u) {
                uint cell=sampleId^(hash(pixelKey^0xf47b8135u)&3u);
                su=(su+float(cell&1u))*0.5;
                sv=(sv+float(cell>>1u))*0.5;
            }
            if(visible) wi=visibleReflection(n,d,m.alpha,su,sv);
            else wi=cosineSample(n,su,sv);
#ifdef RT_GUIDE119
            if(mixWeight==0) wi=guide119(n,wi,float(hash(rng^0x319bc2fdu)>>8u)/16777216.);
#endif
            float l=dot(n,wi);
            if(!(l>0) || (geometric && dot(h.n,wi)<=0)) break;
            if(geometric) beta=beta*horizonMask(h.n,n,wi);
            previousPdf=proposalPdf(m.alpha,mixWeight,n,d,wi);
            if(rough && m.texturePad.x!=0) {
                beta*=layeredTint(depth,m,n,d,wi,warp,weft,coverage)*(l/(PI*previousPdf));
            } else {
                beta*=m.color;
#ifdef RT_GUIDE119
                if(!rough) beta*=l/(PI*previousPdf);
#endif
                if(rough) {
#if RT_FORMULA & 4
                    if(mixWeight==1 && m.invLoss==0) {
                        float a2=m.alpha*m.alpha;
                        float nl=saturate(l);
                        float g1=2*nl/(nl+sqrt(a2+(1-a2)*nl*nl));
#ifdef RT_DAG
                        beta*=auto_weight(g1);
#else
                        beta*=g1;
#endif
                    } else
#endif
                    beta*=ggxWeight(m,n,d,wi)*l/(PI*previousPdf);
                }
            }
        } else if(m.kind==1) {
            wi=normalize(d-2*dot(d,n)*n); beta*=m.color;
        } else {
            float ei=front ? 1 : m.ior, et=front ? m.ior : 1;
            float ci=clamp(-dot(d,n),0.0,1.0), ct, f=fresnel(ci,ei,et,ct);
            if(drawPath(rng,depth,3,sampleId,pixelKey)<f) wi=normalize(d+2*ci*n);
            else {
                if(depth==1) primaryLobe=3;
                float eta=ei/et;
#if !(RT_FORMULA & 8)
                ct=sqrt(max(0.0,1-eta*eta*(1-ci*ci)));
#endif
                wi=normalize(eta*d+(eta*ci-ct)*n);
                beta*=eta*eta; etaScale/=eta*eta;
            }
            beta*=m.color;
        }
        float peak=max(beta.x,max(beta.y,beta.z));
        if(peak<=0) break;
        uint rrDepth=control.y&0x000007ffu;
        // RR depths are capped at 1025 by the host. Higher codes select LOD.
        if(rrDepth>1025u) {
            if(!rough && !delta && m.texturePad.x==0) {
                float q=diffuseLodProbability((rrDepth-1025u)&3u,depth,peak*etaScale);
                if(q<1.0) {
                    float survival=pairedSurvival(pixelKey,sampleId,depth,q);
                    if(survival==0.0) break;
                    beta/=survival;
                }
            }
        } else if((control.y&0x00800000u)!=0 && depth>=2u) {
            // Limit amplification before the ordinary roulette depth.
            float energy=peak*etaScale;
            float q=rrDepth>0 && depth>=rrDepth ? min(0.95,energy)
                    : clamp(energy,depth==2u ? 0.75 : 0.5,1.0);
#ifdef RT_TRANSPORT_POLICY
            // Only lower the survival floor for diffuse tails. Specular
            // paths retain the previous schedule. No hard energy cutoff.
            if(!rough && !delta && (control.y&0x00400000u)==0 && rrDepth==0)
                q=clamp(sqrt(energy),depth==2u ? 0.5 : 0.25,1.0);
#endif
            bool cv=(control.y&0x00400000u)!=0 && (dimensions.w>>24)==0 && (control.z&8u)==0;
            if(cv && depth==3u) q=clamp(energy,0.125,0.95);
            float survival=pairedSurvival(pixelKey,sampleId,depth,q);
            if(cv && depth==2u) {
                float3 proxy=min(0.25*firstLighting,0.04*beta);
                result+=proxy*(survival>0.0 ? 1.0-1.0/survival : 1.0);
            }
            if(survival==0.0) break;
            beta/=survival;
        } else if(rrDepth>0 && depth>=rrDepth) {
            float q=min(0.95,peak*etaScale);
            if(drawPath(rng,depth,6,sampleId,pixelKey)>=q) break;
            beta/=q;
        }
#ifdef RT_CHECKER
        // Diffuse spread is a heuristic. Curvature broadens specular cones;
        // refraction uses an approximate angular scale away from critical angles.
        if(m.kind==0) coneSpread=max(coneSpread,.25);
        else {
            float scale=m.kind==2 ? max(m.ior,1/max(m.ior,1e-6)) : 1;
            coneSpread=scale*(coneSpread+2*h.curvature*coneRadius/max(abs(dot(n,d)),.05));
            if(m.kind==4) coneSpread=max(coneSpread,.5*m.alpha);
        }
#endif
        [branch] if(depth==1 && freshGI && giExporting()) {
            giCandidate=float4(m.color,dot(n,wi));
            if(giGloss) giCandidate=float4(m.color*(ggxWeight(m,n,d,wi)*giCandidate.w/PI),-previousPdf);
        }
#ifdef RT_MATERIAL_ORDER
        uint eventId=m.kind==0 ? 0u : m.kind==4 ? 1u :
            (m.kind==2 && dot(n,wi)<0 ? 3u : 2u);
        uint bucket=m.kind==4 ? min(7u,uint(saturate(m.alpha)*8)) : 0u;
        rayClass=(eventId<<27)|(bucket<<24)|(h.material&0xffffffu);
#endif
        o=offsetPoint(p,h.n,wi); d=wi; ++counts.w;
    }
#ifdef RT_SPECTRAL_PAIR
    // Temporal light bins are unused by the paired, single-frame shader.
    bins[0]+=secondResult;
#elif defined(RT_SPECTRAL_DEPTHS)
    // A miss, emitter or terminated direction also ends all longer prefixes.
    if(!spectralTails()) {
        [unroll] for(uint t=0;t<4;++t) if(cutoffs[t]>lastRecorded) bins[t]+=result;
    }
#endif
    if(freshGI) {
        float3 value=result-firstLighting;
        giFresh(giMean,giStats,value);
        if(giOffer(giPool,value,float(hash(pixelKey^hash(sampleId+123u))>>8)/16777216.0)) {
            giPoint=float4(giStart,giStats.y);
            giEnd=nextVertex;
            if(giCompactMode() && asuint(nextVertex.w)!=0)
                giSurface=giCandidate;
        }
    }
    if(collectTail) {
        diffuseTail+=result-firstLighting;
        ++tailCount;
    }
    if(glossyPath) frameGlossY+=signalY(result);
    if(bouncedPath) frameBounceY+=signalY(max(result-firstLighting,0));
    frameIndirect+=max(result-firstLighting,0);
#ifdef RT_INDIRECT_TAIL
#ifdef RT_KEEP_BRIGHT
    tailDiffuse=tailDiffuse && max(directPart.r,max(directPart.g,directPart.b))<1.0;
#endif
#ifdef RT_LIGHT_SHOULDER
    if(tailDiffuse && bouncedPath) result=directPart+lightShoulder(result-directPart,directPart);
#else
    if(tailDiffuse && bouncedPath) result=directPart+softTail(result-directPart);
#endif
#endif
    return result;
}
#include "mirror_history.hlsli"
#ifdef RT_PATH_WAVE
#include "path_wave.hlsli"
#else

#ifdef RT_SER
[shader("raygeneration")]
void RayGen() {
    uint3 id=DispatchRaysIndex();
#else
#ifndef RT_LANES
#define RT_LANES 1
#endif
#if RT_LANES > 1
groupshared float4 partial[64*RT_LANES];
groupshared uint4 partialCounts[64*RT_LANES];
#endif
#if RT_LANES <= 1
float4 queueMean(uint i) { return outputImage[i]; }
float4 queueMoments(uint i,uint size) { return outputImage[size+i]; }
void queueWrite(uint size,uint slot,uint value) { counters[11+slot]=value; }
uint queueReserve(uint size,uint count) {
    uint base;
    InterlockedAdd(counters[7],count,base);
    InterlockedMax(counters[9],(base+count+8191u)/8192u);
    return base;
}
float pilotRead(uint i,uint size) { return outputImage[4*size+i].y; }
void pilotWrite(uint i,uint size,float value) { outputImage[4*size+i].y=value; }
float feedbackRead(uint i,uint size) { return outputImage[4*size+i].x; }
void feedbackWrite(uint i,uint size,float value) { outputImage[4*size+i].x=value; }
float4 resolveSignal(uint i,uint size) { return outputImage[2*size+i]; }
float4 resolveSurface(uint i,uint size) { return outputImage[5*size+i]; }
float4 resolveReflection(uint i,uint size) { return outputImage[6*size+i]; }
float4 resolveGuide(uint i,uint size) { return outputImage[3*size+i]; }
float4 resolvedBand(uint i,uint size) { return outputImage[4*size+i]; }
#include "../include/adaptive_resolve.inc"
#include "../include/active_queue.inc"
#endif
#ifdef RT_CROSS_TILE
#define CROSS_HLSL
#include "../include/cross_tile.inc"
#endif
#if defined(RT_ISRR) || defined(RT_VGF)
static float3 rrColor;
void render119(uint3 id) {
#else
[numthreads(8,8,RT_LANES)]
void main(uint3 id : SV_DispatchThreadID) {
#endif
#endif
#if RT_LANES <= 1
#ifdef RT_CROSS_TILE
    uint tileLane=(id.y&7u)*8u+(id.x&7u);
    uint2 tileOrigin=id.xy&~7u;
    uint packetKey=0xffffffffu;
    if(tileLane<16u) {
        float2 center=float2(tileOrigin+2u*uint2(tileLane%4u,tileLane/4u))+1;
        float2 film=(2*center/float2(dimensions.xy)-1)*float2(lens.x,-lens.x/lens.y);
        float3 guide=normalize(forward.xyz+right.xyz*film.x+up.xyz*film.y);
        Hit probe=intersect(eye.xyz,guide,1e-6,1e30,false);
        if(probe.found) {
            Material pm=materials[probe.material];
            packetKey=(pm.kind<<27)|(uint(saturate(pm.alpha)*7)<<24)|(probe.material&0xffffffu);
#if RT_CROSS_TILE == 2
            float3 dest=eye.xyz+guide*probe.t+reflect(guide,probe.n);
            uint3 cell=uint3(clamp(floor(dest*4)+128,0,255));
            packetKey=(packetKey&0xff000000u)|(cell.x<<16)|(cell.y<<8)|cell.z;
#endif
        }
    }
    uint sourceLane=packetSource(tileLane,packetKey);
    id.xy=tileOrigin+uint2(sourceLane%8u,sourceLane/8u);
#endif
#if defined(RT_RAY_LOCAL) || defined(RT_CLAS_ORDER)
    // Traverse groups in vertical strips, including a short last strip.
    uint2 grid=(dimensions.xy+7)/8;
    uint rayTile=(id.y/8)*grid.x+id.x/8;
    uint strip=rayTile/(8*grid.y);
    uint rest=rayTile%(8*grid.y);
    uint width=min(8u,grid.x-strip*8);
    id.xy=8*uint2(strip*8+rest%width,rest/width)+(id.xy&7);
#endif
    uint schedule=temporal.z>>16u;
#ifdef RT_LANE_ORDER
    uint2 local130=uint2(id.xy) & 7u;
    uint lane130=laneOrder130(local130.x,local130.y);
    id.xy=id.xy-uint2(local130)+uint2(lane130 & 7u,lane130 >> 3u);
#endif
    if(schedule==0xad0cu) {
        uint tile=uint(outputImage[2073600u+4179729u+id.x/8u].x);
        id.xy=uint2(tile%240u,tile/240u)*8u+(id.xy&7u);
        schedule=0xacc0u;
    }
    if(schedule==0xad0bu) {
        if(outputImage[4147200u+id.x/8u+(id.y/8u)*240u].w==0.) return;
        schedule=0xacc0u;
    }
    if(schedule==0xad0au) {
        lodReduce(temporal.z&7u,id.x+id.y*1920u);
        return;
    }
#ifndef RT_SER
    if(schedule==0xad09u) {
        if(id.x<dimensions.x && id.y<dimensions.y)
            outputImage[id.y*dimensions.x+id.x]=publishBands(id.xy,dimensions.xy);
        return;
    }
#endif
    bool detailMode=schedule==0xacf3u || schedule==0xacf4u || schedule==0xad06u;
    if(detailMode) schedule-=16u;
    bool iterative=schedule==0xace3u || schedule==0xace4u || schedule==0xacf6u;
    if(iterative) schedule-=16u;
    bool feedback=schedule==0xacd3u || schedule==0xacd4u || schedule==0xace6u;
    if(feedback) schedule-=16u;
    splitFilter=schedule==0xacd6u || schedule==0xacd7u || schedule==0xacd8u;
    if(splitFilter) schedule-=16u;
    bool refine = schedule==0xacc7u || schedule==0xacc8u;
    bool guarded = refine || schedule==0xacc1u || schedule==0xacc2u;
#ifndef RT_SER
    if(schedule==0xacc5u || schedule==0xacc6u) {
        if(id.x<dimensions.x && id.y<dimensions.y)
            outputImage[4*dimensions.x*dimensions.y+id.y*dimensions.x+id.x]=
                adaptiveResolve(id.xy,dimensions.xy,schedule==0xacc6u,splitFilter,feedback,iterative,detailMode);
        return;
    }
    if(schedule==0xacc3u || schedule==0xacc4u) {
        selectPixels(id.xy,dimensions.xy,asfloat(temporal.y),schedule==0xacc4u,feedback ? temporal.z&65535u : 0u,iterative,detailMode);
        return;
    }
#endif
    if((schedule==0xacc2u || schedule==0xacc8u) && (temporal.z&65535u)>=5u) {
#ifndef RT_SER
        uint slot=((id.y/8u)*128u+id.x/8u)*64u+(id.y%8u)*8u+id.x%8u;
#else
        uint slot=id.y*dimensions.x+id.x;
#endif
        if(slot>=counters[7]) return;
        uint original=counters[11+slot];
        id.xy=uint2(original%dimensions.x,original/dimensions.x);
    }
    if(id.x>=dimensions.x || id.y>=dimensions.y) return;
    if((schedule==0xacc1u || schedule==0xacc7u) && (temporal.z&65535u)>=5u) {
        if(!counters[11+id.y*dimensions.x+id.x]) return;
    }
#endif
    uint pixel=id.y*dimensions.x+id.x;
#ifdef RT_GUIDE_MASK
    uint2 cell119=id.xy*uint2(8u,4u)/uint2(dimensions.xy);
    guideCell119=cell119.y*8u+cell119.x;
#endif
#if RT_LANES <= 1
    // Non-temporal beauty batches reserve this tag for in-place accumulation.
    bool frameMean = guarded || schedule == 0xacc0u;
    bool firstMean = (temporal.z & 65535u) == 0u;
    if(!guarded && frameMean && !firstMean && asfloat(temporal.y)>0) {
        if(outputImage[pixel].w < 0) return;
    }
#endif
    // Single-frame region rendering reuses groups only when temporal.w is
    // marked by the host. Keep full-frame addressing and camera coordinates.
    if(temporal.w==0xffffffffu && (id.x<groups.x || id.y<groups.y || id.x>=groups.z || id.y>=groups.w)) {
        uint stride=dimensions.x*dimensions.y;
        outputImage[pixel]=0;
#if RT_PROBE == 7
        outputImage[stride+pixel]=0;
        outputImage[2*stride+pixel]=0;
        outputImage[3*stride+pixel]=0;
        outputImage[4*stride+pixel]=0;
        outputImage[5*stride+pixel]=float4(asfloat(0xffffffffu),asfloat(0xffffffffu),0,0);
#elif defined(RT_DENOISE_AOV)
        outputImage[stride+pixel]=0;
        outputImage[2*stride+pixel]=0;
        outputImage[3*stride+pixel]=0;
#endif
        return;
    }
#ifdef RT_RIS_SPATIAL
    spatialRecords[pixel]=(SpatialRecord)0;
#endif
#if RT_PROBE == 1
    // Output-store / FP32 calibration, not a radiance image.
    float4 a=float4(id.xy,1,2)*.0001;
    float4 b=a+.125, c=a+.25, e=a+.375;
    [loop] for(uint j=0;j<dimensions.z;j++) {
        a=mad(a,.99991,.00011);
        b=mad(b,.99993,.00013);
        c=mad(c,.99995,.00015);
        e=mad(e,.99997,.00017);
    }
    outputImage[pixel]=(a+b)+(c+e);
    return;
#endif
    float3 historyColor=0; float2 pixelPosition=0;
    bool blend=false; float risk=0, secondMoment=0;
#if RT_LANES <= 1
    if(control.z & 1024u) {
        bool valid=reuseMirror(id.xy,historyColor,risk,pixelPosition);
        blend=valid && groups.x>=5;
        if(valid && !blend) {
            storeHistory(pixel,historyColor);
            outputImage[pixel]=float4(historyColor,2);
            return;
        }
    }
#endif
#ifdef RT_PAIR_SEED
    uint rng=hash((pixel&~1u) ^ hash(control.x));
#else
    uint rng=hash(pixel ^ hash(control.x));
#endif
    float3 sum=0; float probeAux=0; uint4 counts=0; float omitted=0;
#if RT_PROBE == 7
    float3 diffuseSum=0, specularSum=0;
    PathGuide diffuseGuide, specularGuide;
    diffuseGuide.diffuseHitDistance=1e6; specularGuide.specularHitDistance=1e6;
    bool haveDiffuseGuide=false, haveSpecularGuide=false;
    PathGuide firstGuide=(PathGuide)0; firstGuide.kind=0xffffffffu;
    firstGuide.primitive=0xffffffffu; firstGuide.material=0xffffffffu; bool haveGuide=false;
    // Keep temporal guides independent from the stochastic radiance sample pattern.
    float guideX=(2*(float(id.x)+.5)/float(dimensions.x)-1)*lens.x;
    float guideY=(1-2*(float(id.y)+.5)/float(dimensions.y))*lens.x/lens.y;
    float3 guideDirection=normalize(forward.xyz+right.xyz*guideX+up.xyz*guideY);
    if(intensity.z>.5) InterlockedAdd(counters[6],1u);
    Hit centerHit=intersect(eye.xyz,guideDirection,1e-6,1e30,false);
    if(centerHit.found) {
        Material centerMaterial=materials[centerHit.material];
        float3 centerPoint=eye.xyz+guideDirection*centerHit.t;
        firstGuide.normal=dot(centerHit.n,guideDirection)<0 ? centerHit.n : -centerHit.n;
        firstGuide.viewZ=dot(centerPoint-eye.xyz,forward.xyz);
        firstGuide.roughness=centerMaterial.kind==4 ? sqrt(saturate(centerMaterial.alpha)) : ((centerMaterial.kind==1 || centerMaterial.kind==2) ? 0 : 1);
        firstGuide.kind=centerMaterial.kind;
        firstGuide.primitive=centerHit.primitive;
        firstGuide.material=centerHit.material;
        haveGuide=true;
    }
#endif
    [unroll] for(uint j=0;j<7;j++) lobeBins[j]=0;
    if ((dimensions.w >> 24)==7u) {
        [loop] for(uint j=7;j<7*(control.w+2);++j)
            outputImage[(1+j)*dimensions.x*dimensions.y+pixel]=0;
    }
    float3 bins[4]; [unroll] for(uint b=0;b<4;b++) bins[b]=0;
#ifdef RT_LIGHT_MIX
    uint mixStride=dimensions.x*dimensions.y;
    [loop] for(uint light=0;light<control.w;++light)
        outputImage[(light+1)*mixStride+pixel]=0;
#endif
    uint shadowRng=hash(rng^0xa0761d64u);
    // Zero means no partial quad at this pixel. Coordinates are local
    // to the pixel; the clipped area uses the same half-planes.
    uint cvIndex=0, covered=0;
    uint pixelSpp=dimensions.z;
#ifdef RT_FOCUS120
    float2 focusDelta=(float2(id.xy)+.5)/float2(dimensions.xy)-float2(RT_FOCUS120/100.0,.5);
    if(dot(focusDelta,focusDelta)>.09) pixelSpp=max(1u,pixelSpp/2u);
#endif
#if RT_PROBE == 5 || RT_PROBE == 6 || RT_PROBE == 8 || RT_PROBE == 9 || RT_PROBE == 10
    pixelSpp=1;
#endif
#if RT_LANES <= 1
    bool adaptive=(control.z & 2048u) && groups.x>=19;
    bool pilot=adaptive && groups.w==0;
    if(pilot) pixelSpp=(groups.x==21 || groups.x==31) ? 4u : (groups.x==22 || groups.x==24 || groups.x>=27 ? 2u : 1u);
    if(adaptive && !pilot) {
        float3 preview=pilotColor(pixel);
        if(flatPilot(id.xy,pixel,preview)) {
            outputImage[pixel]=float4(preview,3);
            return;
        }
    }
#endif
    [branch] if(control.z & 16777216u) {
        cvIndex=lights[(groups.z & 0x7fffffffu)+pixel];
        if(groups.z & 0x80000000u) {
            pixelSpp=cvIndex>>24;
            cvIndex &= 0xffffffu;
        }
    }
    float2 jitter=0;
#if defined(RT_OPAQUE_WITNESS) && RT_LANES <= 1
    bool share=refine && splitFilter && (control.y&0x00200000u)!=0;
    uint passId=temporal.z&65535u;
    if((control.y&0x4000u)!=0 && passId==1 && pixel<((dimensions.x+3u)/4u)*((dimensions.y+3u)/4u))
        outputImage[tileBase(dimensions.x,dimensions.y)+pixel]=float4(reduceDepthTile(pixel,dimensions.x,dimensions.y),0);
    if((control.y&0x8000u)!=0 && passId==0 && pixel<65536u)
        counters[11u+dimensions.x*dimensions.y+pixel]=0xffffffffu;
    if(share) {
        uint src=witnessSource(id.x,id.y,dimensions.x,dimensions.y,passId);
        if(src!=0xffffffffu) primaryBlocker=asuint(outputImage[4*dimensions.x*dimensions.y+src].z);
    }
#endif
    if((control.y&0x2000u)!=0) {
        uint area=dimensions.x*dimensions.y;
        uint slot=giLive(area)+pixel;
        if((temporal.z&65535u)!=0) {
            giStats=outputImage[slot+area];
            if(giCompactMode()) {
                giUnpack(asuint(outputImage[slot]),giMean,giPool);
                if(giMean.w==0) giStats.w=1;
            } else {
                giMean=outputImage[slot]; giPool=outputImage[slot+2u*area];
            }
            uint pass=temporal.z&65535u;
            reuseGI=giStats.w==0 && ((pass>=7u && giReady(giMean,giStats,pass,giCompactMode())) ||
                (giCompactMode() && (pass==4u || pass==6u) && giMean.w>=16 && signalY(giMean.xyz)<0.1 &&
                 giStats.x<0.020*giMean.w*(giMean.w-1)*max(0.0001,dot(giMean.xyz,giMean.xyz))));
        } else giStats.y=asfloat(0xffffffffu);
    }
    if((control.y&0x10000u)!=0 && (temporal.z&65535u)!=0) {
        tailHistory=outputImage[8u*dimensions.x*dimensions.y+pixel];
        tailFace=asuint(tailHistory.w);
    }
    uint initial=rng, side=uint(sqrt(float(pixelSpp))+.5);
#if RT_LANES > 1
    for(uint s=id.z;s<pixelSpp;s+=RT_LANES) {
#else
    for(uint s=0;s<pixelSpp;++s) {
#endif
        if(control.z & 128u) {
            rng=hash(initial ^ hash(s+1));
            float2 u;
            u.x=random(rng); u.y=random(rng);
            [branch] if(control.z & 0x80000000u)
                jitter=(float2(cameraShift(s,0,initial),cameraShift(s,1,initial))+.5)/8388608.;
            else if((control.z & 16384u) && pixelSpp<=8388608u)
                jitter=(float2(cameraSobol(s,0,initial),cameraSobol(s,1,initial))+.5)/8388608.;
            else if((control.z & 12288u) && side<=64 && side*side==pixelSpp) {
                uint sharedAxis=control.z & 8192u;
                jitter=min((float2(cameraBin(s,side,0,sharedAxis,initial),
                                   cameraBin(s,side,1,sharedAxis,initial))+u)/pixelSpp,.99999994);
            }
            else if((control.z & 512u) && (s & 1u)) jitter=1-jitter;
            else if((control.z & 256u) && side*side==pixelSpp)
                jitter=(float2(s%side,s/side)+u)/side;
            else jitter=u;
        }
#ifndef RT_LIGHT_MIX
        else if((control.z & 8u) && (s & 1u)) jitter=1-jitter;
#endif
        else { jitter.x=random(rng); jitter.y=random(rng); }
#if RT_PROBE == 5 || RT_PROBE == 6 || RT_PROBE == 8 || RT_PROBE == 9 || RT_PROBE == 10
        jitter=.5;
#elif defined(RT_MATCHED_CENTER)
        jitter=.5;
#endif
#if RT_PROBE == 7
        if(intensity.z>.5) jitter=.5;
#endif
#if RT_LANES <= 1
        if(pilot && groups.x!=21) jitter=pilotOffset(id.xy,s);
#endif
        [branch] if(cvIndex) {
            bool inside=true;
            [unroll] for(uint j=0;j<4;j++) {
                uint k=cvIndex+4+3*j;
                float3 edge=asfloat(uint3(lights[k],lights[k+1],lights[k+2]));
                inside=inside && dot(edge,float3(jitter,1))>=0;
            }
            covered+=uint(inside);
        }
        float x=(2*(float(id.x)+jitter.x)/float(dimensions.x)-1)*lens.x;
        float y=(1-2*(float(id.y)+jitter.y)/float(dimensions.y))*lens.x/lens.y;
        float3 d=normalize(forward.xyz+right.xyz*x+up.xyz*y);
        float pupilWeight=1;
        float3 rayEye=eye.xyz;
#if RT_PROBE == 0
        if(forward.w>0) {
            // Independent lens samples keep the path sampler's dimensions unchanged.
            uint lensState=hash(initial ^ hash(s+0x19d32ab1u));
            float radial=random(lensState);
            float v=random(lensState);
            float angle=2*PI*v;
            float2 edgeDir=float2(cos(angle),sin(angle));
            uint packedPupil=uint(up.w<0 ? -1-up.w : up.w);
            float blades=packedPupil&63;
            if(blades>=3) {
                float sector=v*blades, h=PI/blades;
                float theta=2*h*floor(sector);
                float2 axis=float2(cos(theta),sin(theta));
                edgeDir=cos(h)*axis+sin(h)*(2*frac(sector)-1)*float2(-axis.y,axis.x);
            }
            float2 center=-(((packedPupil>>6)&511)/511.)*float2(x,y);
            if(up.w<0) {
                // https://github.com/lagmajin/rendering-notes/blob/main/optics/pupil-clipping.md
                // Intersect the radial segment with the projected circular stop.
                float a=dot(edgeDir,edgeDir), b=dot(center,edgeDir);
                float discriminant=b*b+a*(1-dot(center,center));
                if(discriminant<=0) continue;
                float root=sqrt(discriminant);
                float lo=saturate((b-root)/a), hi=saturate((b+root)/a);
                pupilWeight=(hi-lo)*(hi+lo);
                if(pupilWeight<=0) continue;
                radial=lo*lo+radial*pupilWeight;
            }
            float2 unitPupil=sqrt(radial)*edgeDir;
            if(up.w>=0 && any(center!=0) && dot(unitPupil-center,unitPupil-center)>1) continue;
            float2 pupil=unitPupil*forward.w;
            float3 offset=right.xyz*pupil.x+up.xyz*pupil.y;
            float spherical=(int(packedPupil>>15)-255)/255.;
            rayEye+=offset;
            d=normalize(d*(right.w/dot(d,forward.xyz))-offset+
                        offset*(spherical*(2*dot(unitPupil,unitPupil)-1)));
        }
#endif
        float sampleAux=0;
#if RT_PROBE == 2
        float3 sampleColor=abs(d);
#elif RT_PROBE == 5 || RT_PROBE == 6 || RT_PROBE == 8 || RT_PROBE == 9 || RT_PROBE == 10
        Hit probeHit=intersect(eye.xyz,d,1e-6,1e30,false);
        float3 sampleColor=0;
        if(probeHit.found) {
            Material probeMaterial=materials[probeHit.material];
            float roughness=(probeMaterial.kind==1 || probeMaterial.kind==2) ? 0 : probeMaterial.kind==4 ? sqrt(saturate(probeMaterial.alpha)) : 1;
            float3 hitPoint=eye.xyz+d*probeHit.t;
            float3 normal=dot(probeHit.n,d)<0 ? probeHit.n : -probeHit.n;
            if(RT_PROBE==5) {
                sampleColor=normal;
                sampleAux=roughness;
            } else {
                sampleColor=(RT_PROBE==9 || RT_PROBE==10) ? 0 : float3(dot(hitPoint-eye.xyz,forward.xyz),roughness,float(probeMaterial.kind));
                sampleAux=1e6;
                if(RT_PROBE!=9 && RT_PROBE!=10 && probeMaterial.kind==1) {
                    float3 reflected=reflect(d,normal);
                    Hit reflectedHit=intersect(offsetPoint(hitPoint,normal,reflected),reflected,1e-6,1e30,false);
                    if(reflectedHit.found && (RT_PROBE!=8 || reflectedHit.t>2e-5)) sampleAux=reflectedHit.t;
                } else if(RT_PROBE==8 && probeMaterial.kind==0) {
                    uint bounceRng=hash(pixel ^ hash(control.x));
                    float su=random(bounceRng),sv=random(bounceRng);
                    float3 scattered=cosineSample(normal,su,sv);
                    Hit scatteredHit=intersect(offsetPoint(hitPoint,normal,scattered),scattered,1e-6,1e30,false);
                    if(scatteredHit.found && scatteredHit.t>2e-5) sampleAux=scatteredHit.t;
                } else if((RT_PROBE==9 || RT_PROBE==10) && (probeMaterial.kind==0 || probeMaterial.kind==1)) {
                    uint bounceRng=hash(pixel ^ hash(control.x));
                    float3 scattered;
                    if(probeMaterial.kind==1) scattered=reflect(d,normal);
                    else {
                        float su=random(bounceRng),sv=random(bounceRng);
                        scattered=cosineSample(normal,su,sv);
                    }
                    float3 scatteredOrigin=offsetPoint(hitPoint,probeHit.n,scattered);
                    Hit scatteredHit=intersect(scatteredOrigin,scattered,1e-6,1e30,false);
                    if(scatteredHit.found && scatteredHit.t>2e-5) {
                        sampleAux=scatteredHit.t;
                        Material nextMaterial=materials[scatteredHit.material];
                        if(nextMaterial.kind==3 && dot(scatteredHit.n,-scattered)>0) {
                            sampleColor=probeMaterial.color*nextMaterial.color;
                        } else if(RT_PROBE==10 && (nextMaterial.kind==0 || nextMaterial.kind==1)) {
                            float3 nextNormal=dot(scatteredHit.n,scattered)<0 ? scatteredHit.n : -scatteredHit.n;
                            float3 nextDirection;
                            if(nextMaterial.kind==1) nextDirection=reflect(scattered,nextNormal);
                            else {
                                float su=random(bounceRng),sv=random(bounceRng);
                                nextDirection=cosineSample(nextNormal,su,sv);
                            }
                            float3 nextOrigin=offsetPoint(scatteredOrigin+scattered*scatteredHit.t,
                                                          scatteredHit.n,nextDirection);
                            Hit terminalHit=intersect(nextOrigin,nextDirection,1e-6,1e30,false);
                            sampleAux=terminalHit.found && terminalHit.t>2e-5 ? terminalHit.t : 1e6;
                            if(terminalHit.found && terminalHit.t>2e-5) {
                                Material terminalMaterial=materials[terminalHit.material];
                                if(terminalMaterial.kind==3 && dot(terminalHit.n,-nextDirection)>0)
                                    sampleColor=probeMaterial.color*nextMaterial.color*terminalMaterial.color;
                            }
                        }
                    }
                }
            }
        }
#elif RT_PROBE == 3 || RT_PROBE == 4
        Hit probeHit=intersect(eye.xyz,d,1e-6,1e30,false);
        float3 sampleColor=0;
        if(probeHit.found) {
            sampleColor=saturate(-dot(d,probeHit.n)).xxx;
#if RT_PROBE == 4
            sampleColor*=probeHit.quadIndex!=0xffffffffu && materials[probeHit.material].kind==3
                       ? emitterRadiance(quads[probeHit.quadIndex],-d)
                       : materials[probeHit.material].color;
#endif
        }
#else
#if RT_PROBE == 7
        PathGuide sampleGuide;
        float3 sampleColor=trace(rayEye,d,rng,counts,omitted,bins,shadowRng,s,initial,pixelSpp,pixel,
                                 sampleGuide,centerHit,intensity.w>.5);
        if(sampleGuide.kind==1 || sampleGuide.kind==2 || sampleGuide.kind==4) {
            specularSum+=sampleColor;
            if(!haveSpecularGuide) { specularGuide=sampleGuide; haveSpecularGuide=true; }
        } else if(sampleGuide.kind!=0xffffffffu) {
            diffuseSum+=sampleColor;
            if(!haveDiffuseGuide) { diffuseGuide=sampleGuide; haveDiffuseGuide=true; }
        }
#else
        float3 sampleColor=trace(rayEye,d,rng,counts,omitted,bins,shadowRng,s,initial,pixelSpp,pixel);
#endif
#endif
        sampleColor*=pupilWeight;
        sum+=sampleColor;
        probeAux+=sampleAux;
#if RT_LANES <= 1
        if((blend && groups.x>=12) || (pilot && pixelSpp>1))
            secondMoment+=dot(sampleColor,sampleColor);
#endif
    }
#if RT_LANES > 1
    uint local=(id.y%8)*8+(id.x%8);
    partial[local+64*id.z]=float4(sum,covered);
    if(control.z & 2u) partialCounts[local+64*id.z]=counts;
    GroupMemoryBarrierWithGroupSync();
    if(id.z!=0) return;
    [unroll] for(uint lane=1;lane<RT_LANES;lane++) {
        float4 other=partial[local+64*lane];
        sum+=other.xyz;
        covered+=uint(other.w);
        if(control.z & 2u) counts+=partialCounts[local+64*lane];
    }
#endif
    [branch] if(cvIndex) {
        float3 Le=asfloat(uint3(lights[cvIndex],lights[cvIndex+1],lights[cvIndex+2]));
        sum+=Le*(asfloat(lights[cvIndex+3])*pixelSpp-float(covered));
    }
    uint stride=dimensions.x*dimensions.y;
    if((control.y&0x2000u)!=0 && (control.y&0x40000u)==0 && !reuseGI) {
        uint slot=giLive(stride)+pixel;
        outputImage[slot+stride]=giStats;
        if(giCompactMode()) outputImage[slot]=asfloat(giPack(giMean,giPool));
        else { outputImage[slot]=giMean; outputImage[slot+2u*stride]=giPool; }
    }
    if((control.y&0x10000u)!=0 && (temporal.z&65535u)<8u) {
        float weight=1.0/float((temporal.z&65535u)+1u);
        outputImage[8u*stride+pixel]=float4(lerp(tailHistory.xyz,diffuseTail/float(pixelSpp),weight),
            asfloat(tailCount==pixelSpp ? tailFace : 0xffffffffu));
    }
#if defined(RT_OPAQUE_WITNESS) && RT_LANES <= 1
    if(giExporting()) {
        uint base=7u*stride;
        if(giCompactMode() && (control.y&0x800u)!=0) base+=3u*stride+4u;
        if(pixel==0) {
            outputImage[base]=eye; outputImage[base+1]=forward;
            outputImage[base+2]=right; outputImage[base+3]=up;
        }
        if((control.y&0x2000u)!=0) {
            uint slot=base+4u+pixel;
            outputImage[slot]=giPoint;
            outputImage[slot+stride]=giStats.w==0 && giMean.w==float(pixelSpp) ? giEnd : float4(0,0,0,0);
            if(giCompactMode()) {
                giPool.w*=float(pixelSpp)/max(1.0,giMean.w+giStats.z);
                outputImage[slot+2u*stride]=asfloat(giPack(giSurface,giPool));
            } else outputImage[slot+2u*stride]=giPool;
        } else {
            outputImage[base+4+pixel]=float4(asfloat(primaryBlocker),asfloat(backupBlocker),frameGuide.w,0);
        }
        if((control.y&0x40000u)!=0) return;
    }
    if(materialWaves()) outputImage[4u*stride+pixel].w=asfloat(primaryBin);
    if(share && witnessWriter(id.x,id.y,passId)) outputImage[4*stride+pixel].z=asfloat(primaryBlocker);
#endif
#ifdef RT_LIGHT_MIX
    // Dedicated output: unlit remainder, one unit-white contribution per
    // light, and the environment contribution. Accumulate the latter two
    // non-light terms directly to avoid cancellation against bright lights.
    [loop] for(uint light=0;light<control.w;++light) {
        uint layer=(light+1)*stride+pixel;
        outputImage[layer]=float4(outputImage[layer].xyz/float(pixelSpp),1);
    }
    outputImage[pixel]=float4(bins[2]/float(pixelSpp),1);
    outputImage[(control.w+1)*stride+pixel]=float4(bins[1]/float(pixelSpp),1);
    return;
#endif
    if ((dimensions.w >> 24)==7u) {
        [loop] for(uint j=7;j<7*(control.w+2);++j) {
            uint addr=(1+j)*stride+pixel;
            outputImage[addr]=float4(outputImage[addr].xyz/float(pixelSpp),1);
        }
    }
    if ((dimensions.w >> 24) >= 6u) {
        [unroll] for (uint j=0;j<7;++j)
            outputImage[(j+1)*stride+pixel]=float4(lobeBins[j]/float(pixelSpp),1);
    }
    if ((dimensions.w >> 24) == 5u) {
        [unroll] for (uint k=0; k<4; ++k)
            outputImage[(k+1)*stride+pixel]=float4(bins[k]/float(pixelSpp),1);
    }
#ifdef RT_DENOISE_AOV
    outputImage[stride+pixel]=float4(bins[1]/float(pixelSpp),1);
    outputImage[2*stride+pixel]=float4(bins[2]/float(pixelSpp),1);
    outputImage[3*stride+pixel]=float4(bins[3]/float(pixelSpp),1);
#endif
#ifdef RT_SPECTRAL_PAIR
    outputImage[stride+pixel]=float4(bins[0]/float(pixelSpp),1);
#elif defined(RT_SPECTRAL_DEPTHS)
    [unroll] for(uint t=0;t<4;++t) if(spectralCutoffs()[t]!=0)
        outputImage[(1+t)*stride+pixel]=float4(bins[t]/float(pixelSpp),1);
#endif
    if(control.z & 8u) {
        float4 gains=0;
        [unroll] for(uint j=0;j<4;j++) gains[groups[j]]=intensity[j];
        if(control.z & 32u) {
            // Fetch all previous groups before overwriting any remapped slot.
            float4 saved[4];
            [unroll] for(uint j=0;j<4;j++) {
                uint slot=(temporal.w>>(4*j))&15;
                saved[j]=0;
                if(slot<3) saved[j]=outputImage[(6+slot)*stride+pixel];
            }
            if(temporal.y) sum=0;
            for(uint k=0;k<temporal.y;k++) {
                float4 next=saved[k]+float4(bins[k],pixelSpp);
                outputImage[(6+k)*stride+pixel]=next;
                sum+=gains[k]*next.xyz/next.w;
            }
        } else for(uint k=0;k<temporal.y;k++) {
            uint index=(6+k)*stride+pixel;
            float3 old=0;
            if(temporal.z) old=outputImage[index].xyz;
            sum+=gains[k]*old;
            outputImage[index]=float4(old+bins[k],0);
        }
    }
    // Extra UAV storage exists only for this diagnostic. Pack three
    // four-vectors per pixel, with zero reserved for invalid indices.
    if((control.z & 1024u) && groups.x==18) {
        float3 current=sum*.25;
        float v=blend ? max(0,(secondMoment-4*dot(current,current))/12) : 0;
        outputImage[2*stride+pixel]=blend ? float4(pixelPosition,0,0) : 0;
        outputImage[stride+pixel]=blend ? float4(historyColor,risk) : 0;
        outputImage[pixel]=float4(current,v);
        return;
    }
    if(blend) {
        // Same gate as mode 3. Four new samples and sixteen old samples.
        float3 current=sum*.25;
        float beta=groups.x==5 ? .5 : .8;
        float3 diff=current-historyColor;
        float residual=dot(diff,diff);
        if(groups.x==7) {
            // Heuristic disagreement penalty, not an independent bias estimate.
            float v=max(1e-6,.01*dot(historyColor,historyColor));
            beta=v/(1.25*v+residual);
        }
        if(groups.x==8) beta=residual<.0004 ? 1 : 0;
        [branch] if(groups.x==9) beta=asfloat(lights[control.w+3*stride+pixel]);
        if(groups.x==10 || groups.x==11) {
            float scale=max(1e-6,.04*dot(historyColor,historyColor));
            beta=.5*scale/(scale+risk);
        }
        if(groups.x>=12) {
            // IID proxy for variance of a four-sample mean. Stratification and
            // fitting on the same samples make this a heuristic, not unbiased.
            float v=max(0,(secondMoment-4*dot(current,current))/12);
            float discrepancy=groups.x==13 ? risk : residual;
            if(groups.x<=13) beta=v/max(1e-7,1.25*v+discrepancy);
            else if(groups.x==17) {
                // Diagnostics only: write the variance proxy on accepted pixels.
                outputImage[pixel]=float4(v,v,v,2);
                return;
            } else {
                // Clip the history displacement along its RGB direction.
                // Three / one standard errors, or a quadratic tail at two.
                float ratio=v/max(1e-30,residual);
                if(groups.x==16) beta=.8*saturate(4*ratio);
                else beta=.8*min(1,(groups.x==14 ? 3.0 : 1.0)*sqrt(ratio));
            }
        }
        sum=4*lerp(current,historyColor,beta);
    }
#if RT_LANES <= 1
    if(pilot) {
        float3 c=sum/float(pixelSpp);
        counters[4*pixel]=asuint(c.r);
        counters[4*pixel+1]=asuint(c.g);
        counters[4*pixel+2]=asuint(c.b);
        counters[4*pixel+3]=asuint(max(0.,secondMoment-pixelSpp*dot(c,c)));
        return;
    }
    if(!adaptive)
#endif
    storeHistory(pixel,sum/float(pixelSpp));
#if RT_PROBE == 5 || RT_PROBE == 6 || RT_PROBE == 8 || RT_PROBE == 9 || RT_PROBE == 10
    outputImage[temporal.x*stride+pixel]=float4(sum/float(pixelSpp),probeAux/float(pixelSpp));
#elif RT_PROBE == 7
    outputImage[temporal.x*stride+pixel]=float4(sum/float(pixelSpp),1);
    outputImage[stride+pixel]=float4(diffuseSum/float(pixelSpp),haveDiffuseGuide ? diffuseGuide.diffuseHitDistance : 1e6);
    outputImage[2*stride+pixel]=float4(specularSum/float(pixelSpp),haveSpecularGuide ? specularGuide.specularHitDistance : 1e6);
    outputImage[3*stride+pixel]=float4(firstGuide.normal,firstGuide.roughness);
    outputImage[4*stride+pixel]=float4(firstGuide.viewZ,0,0,firstGuide.kind==0xffffffffu ? -1 : float(firstGuide.kind));
    outputImage[5*stride+pixel]=float4(asfloat(firstGuide.primitive),asfloat(firstGuide.material),0,0);
#else
#if RT_LANES <= 1
    if(frameMean) {
        float tolerance = asfloat(temporal.y);
        float4 previous = 0, moments = 0;
        if(!firstMean) {
            previous = (temporal.z==0xad0b0002u || temporal.z==0xad0c0002u) ? outputImage[2073600u+pixel] : outputImage[pixel];
            if(tolerance>0) moments = outputImage[stride+pixel];
        }
        float4 oldMoments=moments;
        if(guarded) outputImage[pixel] = guardedMoments(sum/float(pixelSpp), previous, moments,
            tolerance, frameGlossy, length(frameIndirect)/float(pixelSpp));
        else outputImage[pixel] = updateMoments(sum/float(pixelSpp), previous, moments, tolerance);
        if(refine) {
            float4 signals=0;
            if(!firstMean) signals=outputImage[2*stride+pixel];
            refineStop(previous,sum/float(pixelSpp),frameGlossY/float(pixelSpp),frameBounceY/float(pixelSpp),
                       tolerance,moments,signals,oldMoments.w,oldMoments.x+oldMoments.y+oldMoments.z);
            outputImage[2*stride+pixel]=signals;
            if(firstMean) outputImage[3*stride+pixel]=frameGuide;
            if(splitFilter) {
                float4 history=0;
                // Average jittered texture guides, avoiding one random texel per pixel.
                if(!firstMean) {
                    history=outputImage[6*stride+pixel];
                    float4 prior=outputImage[5*stride+pixel];
                    frameSurface.xyz=prior.xyz+(frameSurface.xyz-prior.xyz)/(previous.w+1.0);
                    frameSurface.w=prior.w;
                }
                outputImage[5*stride+pixel]=frameSurface;
                outputImage[6*stride+pixel]=reflectionHistory(history,previous.w,
                    frameReflection/float(pixelSpp),sum/float(pixelSpp));
            }
        }
        if(tolerance>0) outputImage[stride+pixel] = moments;
    } else
#endif
#ifdef RT_LIVE
    {
    float3 resolvedLive=liveResolve(pixel,dimensions.x,dimensions.y,groups.w,
        sum/float(pixelSpp),float4(frameGuide.xyz,liveDepth),eye.xyz,forward.xyz,right.xyz,
        up.xyz,lens.x,groups.z==1,groups.z>=2);
#ifdef RT_VGF
    rrColor=resolvedLive;
#else
    outputImage[pixel]=float4(resolvedLive,1);
#endif
    }
#else
#if defined(RT_ISRR) || defined(RT_VGF)
    rrColor=sum/float(pixelSpp);
#else
    outputImage[temporal.x*stride+pixel]=float4(((control.z & 32u) && temporal.y) ? sum : sum/float(pixelSpp+temporal.z),blend ? 2 : 1);
#endif
#endif
#endif
    if((control.z & 2u)!=0) {
        float pixelBound=omitted/float(pixelSpp);
        if((control.z & 4u)!=0) {
            uint4 total=WaveActiveSum(counts);
            float maxBound=WaveActiveMax(pixelBound);
            if(WaveIsFirstLane()) {
                InterlockedAdd(counters[0],total.x);
                InterlockedAdd(counters[1],total.y);
                InterlockedAdd(counters[2],total.z);
                InterlockedAdd(counters[3],total.w);
                InterlockedMax(counters[4],asuint(maxBound));
            }
        } else {
            InterlockedAdd(counters[0],counts.x);
            InterlockedAdd(counters[1],counts.y);
            InterlockedAdd(counters[2],counts.z);
            InterlockedAdd(counters[3],counts.w);
            InterlockedMax(counters[4],asuint(pixelBound));
        }
    }
}

#endif
#ifdef RT_RIS_SPATIAL
// Re-evaluate a stored area-light sample at a receiver. The target is the
// luminance of the same proposal-corrected MIS contribution as the first pass.
float3 spatialContribution(SpatialRecord receiver,uint qi,float3 lp,out float target) {
    target=0;
    if(!receiver.pointValid.w) return 0;
    Quad q=quads[qi];
    float3 v=lp-receiver.pointValid.xyz;
    float d2=dot(v,v);
    if(d2<=0) return 0;
    float3 wi=v*rsqrt(d2);
    float cs=max(0.,dot(receiver.normalTarget.xyz,wi));
    float projected=max(0.,dot(emitterAreaVector(q),-wi));
    if(cs<=0 || projected<=0) return 0;
    float pl=(1./control.w)*d2/projected, pb=cs/PI;
    float3 c=receiver.albedoSum.xyz*emitterRadiance(q,-wi)*(cs/(PI*pl)*areaMis130(MIS_LIGHT_DENSITY(pl),pb));
    target=dot(c,float3(.2126,.7152,.0722));
    if(!isfinite(target) || target<=0) { target=0; return 0; }
    return c;
}
bool compatible(SpatialRecord a,SpatialRecord b) {
    return b.pointValid.w>0 && a.ids.z==b.ids.z &&
        dot(a.normalTarget.xyz,b.normalTarget.xyz)>.9 &&
        length(a.pointValid.xyz-b.pointValid.xyz)<.5;
}
void mergeSpatial(uint pixel,SpatialRecord local,SpatialRecord other,uint salt) {
    float otherTarget=0, incoming=0;
    float3 otherAtLocal=0;
    if(other.normalTarget.w>0) {
        otherAtLocal=spatialContribution(local,other.ids.x,other.samplePoint.xyz,otherTarget);
        incoming=other.albedoSum.w*otherTarget/other.normalTarget.w;
    }
    float total=local.albedoSum.w+incoming;
    if(total<=0 || !isfinite(total)) return;
    uint rng=hash(pixel^hash(control.x^salt));
    bool takeOther=incoming>0 && (local.albedoSum.w<=0 || random(rng)*total<incoming);
    uint qi=takeOther ? other.ids.x : local.ids.x;
    float3 lp=takeOther ? other.samplePoint.xyz : local.samplePoint.xyz;
    float target=takeOther ? otherTarget : local.normalTarget.w;
    if(target<=0) return;
    float ignored;
    spatialContribution(other,qi,lp,ignored);
    uint count=local.ids.y+(ignored>0 ? other.ids.y : 0);
    float3 replacement;
    if(!takeOther) {
        // The local first pass already traced this exact shadow segment.
        replacement=local.direct.xyz*(total*float(local.ids.y)/(float(count)*local.albedoSum.w));
    } else {
        float3 c=spatialContribution(local,qi,lp,ignored);
        float3 p=local.pointValid.xyz,n=local.normalTarget.xyz;
        float3 wi=normalize(lp-p),so=offsetPoint(p,n,wi),sd=lp-so;
        float dist=length(sd);
        if(dist<=2e-5 || intersect(so,sd/dist,1e-6,dist-2e-5,true).found) c=0;
        replacement=c*(total/(float(count)*target));
    }
    float4 old=outputImage[pixel];
    outputImage[pixel]=float4(old.xyz-local.direct.xyz+replacement,old.w);
}
[numthreads(8,8,1)]
void spatialMain(uint3 id:SV_DispatchThreadID) {
    if(id.x>=dimensions.x || id.y>=dimensions.y) return;
    uint pixel=id.y*dimensions.x+id.x;
    SpatialRecord local=spatialRecords[pixel];
    if(!local.pointValid.w) return;
    SpatialRecord other=(SpatialRecord)0;
    if(id.x+1<dimensions.x) other=spatialRecords[pixel+1];
    if(!compatible(local,other) && id.x>0) other=spatialRecords[pixel-1];
    if(compatible(local,other)) mergeSpatial(pixel,local,other,0xbb67ae85u);
}
[numthreads(8,8,1)]
void temporalMain(uint3 id:SV_DispatchThreadID) {
    if(id.x>=dimensions.x || id.y>=dimensions.y) return;
    uint pixel=id.y*dimensions.x+id.x;
    SpatialRecord local=spatialRecords[pixel];
    if(!local.pointValid.w) return;
    // A switched-off emitter or changed light geometry invalidates the previous reservoir support.
    if(intensity.y<0) {
        InterlockedAdd(counters[1],1);
        return;
    }
    bool moving=intensity.z>0 && local.ids.w==(0x80000000u|uint(intensity.z-1));
    if(moving && intensity.w==0) {
        InterlockedAdd(counters[1],1);
        InterlockedAdd(counters[2],1);
        return;
    }
    // Translation maps the current sphere point into the previous scene.
    // The normal is unchanged by translation.
    SpatialRecord mapped=local;
    if(moving) mapped.pointValid.x+=intensity.w;
    float3 previousEye=eye.xyz+right.xyz*intensity.x;
    float3 v=mapped.pointValid.xyz-previousEye;
    float z=dot(v,forward.xyz);
    float2 uv=0;
    if(z>0) {
        uv.x=.5*(dot(v,right.xyz)/(z*lens.x)+1);
        uv.y=.5*(1-dot(v,up.xyz)/(z*lens.x)*lens.y);
    }
    bool valid=z>0 && all(uv>=0) && all(uv<1);
    SpatialRecord old=(SpatialRecord)0;
    if(valid) {
        uint2 xy=min(uint2(uv*float2(dimensions.xy)),dimensions.xy-1);
        old=historyRecords[xy.y*dimensions.x+xy.x];
        bool samePrimitive=local.ids.w==old.ids.w && local.pointValid.w==old.pointValid.w;
        if(!samePrimitive && old.pointValid.w>0) InterlockedAdd(counters[3],1);
        valid=compatible(mapped,old) && samePrimitive;
    }
    // Count accepted and rejected diffuse receivers for diagnostics.
    if(valid) {
        InterlockedAdd(counters[0],1);
        if(moving) InterlockedAdd(counters[4],1);
        mergeSpatial(pixel,local,old,0x3c6ef372u);
    } else InterlockedAdd(counters[1],1);
}
#endif

#ifdef RT_WAVEFRONT_PRIMARY
#ifdef RT_WAVEFRONT_BUILD_DISPATCH
[numthreads(1,1,1)]
void wavefrontBuildDispatch() {
    uint count=counters[1];
    wavefrontDispatchArgs.Store(0,max(1u,(count+63u)/64u));
    wavefrontDispatchArgs.Store(4,1u);
    wavefrontDispatchArgs.Store(8,1u);
}
#endif

[numthreads(8,8,1)]
void wavefrontGenerate(uint3 id : SV_DispatchThreadID) {
    if(id.x>=dimensions.x || id.y>=dimensions.y) return;
    float x=(2*(float(id.x)+.5)/float(dimensions.x)-1)*lens.x;
    float y=(1-2*(float(id.y)+.5)/float(dimensions.y))*lens.x/lens.y;
    float3 d=normalize(forward.xyz+right.xyz*x+up.xyz*y);
    uint pixel=id.y*dimensions.x+id.x;
#ifdef RT_WAVEFRONT_COMPACT
    if(pixel==0) { counters[0]=0; counters[1]=0; }
#endif
    WavefrontRay ray;
    ray.originMin=float4(eye.xyz,1e-6);
    ray.directionMax=float4(d,1e30);
    wavefrontRays[pixel]=ray;
}

[numthreads(8,8,1)]
void wavefrontIntersect(uint3 id : SV_DispatchThreadID) {
    if(id.x>=dimensions.x || id.y>=dimensions.y) return;
    uint pixel=id.y*dimensions.x+id.x;
    WavefrontRay ray=wavefrontRays[pixel];
    float3 direction=ray.directionMax.xyz;
    Hit h=intersect(ray.originMin.xyz,direction,ray.originMin.w,ray.directionMax.w,false);
    float3 normal=0;
    float roughness=0;
    if(h.found) {
        Material m=materials[h.material];
        normal=dot(h.n,direction)<0 ? h.n : -h.n;
        roughness=(m.kind==1 || m.kind==2) ? 0 : m.kind==4 ? sqrt(saturate(m.alpha)) : 1;
    }
#ifdef RT_WAVEFRONT_COMPACT
    if(h.found) {
        uint queueIndex;
        InterlockedAdd(counters[0],1,queueIndex);
        uint base=queueIndex*5;
        wavefrontQueue[base]=pixel;
        wavefrontQueue[base+1]=asuint(normal.x);
        wavefrontQueue[base+2]=asuint(normal.y);
        wavefrontQueue[base+3]=asuint(normal.z);
        wavefrontQueue[base+4]=asuint(roughness);
    } else outputImage[pixel]=0;
#else
    outputImage[pixel]=float4(normal,roughness);
#endif
}

#ifdef RT_WAVEFRONT_COMPACT
[numthreads(64,1,1)]
void wavefrontShade(uint3 id : SV_DispatchThreadID) {
    uint queueIndex=id.x;
    if(queueIndex>=counters[0]) return;
    uint base=queueIndex*5;
    uint pixel=wavefrontQueue[base];
    outputImage[pixel]=float4(asfloat(wavefrontQueue[base+1]),asfloat(wavefrontQueue[base+2]),
                              asfloat(wavefrontQueue[base+3]),asfloat(wavefrontQueue[base+4]));
}
#endif

#ifdef RT_WAVEFRONT_BOUNCE
[numthreads(8,8,1)]
void wavefrontBounceIntersect(uint3 id : SV_DispatchThreadID) {
    if(id.x>=dimensions.x || id.y>=dimensions.y) return;
    uint pixel=id.y*dimensions.x+id.x;
    WavefrontRay ray=wavefrontRays[pixel];
    float3 direction=ray.directionMax.xyz;
    Hit h=intersect(ray.originMin.xyz,direction,ray.originMin.w,ray.directionMax.w,false);
    float4 result=0;
    bool appendQueueRay=false;
    float3 queuedOrigin=0,queuedDirection=0,queuedThroughput=0;
    uint queuedRng=0;
    if(h.found) {
        Material m=materials[h.material];
        float3 hitPosition=ray.originMin.xyz+direction*h.t;
        float3 normal=dot(h.n,direction)<0 ? h.n : -h.n;
        float roughness=(m.kind==1 || m.kind==2) ? 0 : m.kind==4 ? sqrt(saturate(m.alpha)) : 1;
#ifdef RT_WAVEFRONT_TRANSPORT
        result=float4(0,0,0,1e6);
#else
        result=float4(dot(hitPosition-eye.xyz,forward.xyz),roughness,float(m.kind),1e6);
#endif
        if(m.kind==1 || m.kind==0) {
            uint bounceRng=hash(pixel ^ hash(control.x));
            float3 scattered;
            if(m.kind==1) scattered=reflect(direction,normal);
            else {
                float su=random(bounceRng),sv=random(bounceRng);
                scattered=cosineSample(normal,su,sv);
            }
            float3 origin=offsetPoint(hitPosition,h.n,scattered);
#ifdef RT_WAVEFRONT_GROUP_APPEND
            appendQueueRay=true;
            queuedOrigin=origin;
            queuedDirection=scattered;
            queuedThroughput=m.color;
            queuedRng=bounceRng;
#else
            uint queueIndex;
            InterlockedAdd(counters[0],1,queueIndex);
            uint base=queueIndex*7;
#ifdef RT_WAVEFRONT_TRANSPORT
            base=queueIndex*11;
#endif
            wavefrontQueue[base]=pixel;
            wavefrontQueue[base+1]=asuint(origin.x);
            wavefrontQueue[base+2]=asuint(origin.y);
            wavefrontQueue[base+3]=asuint(origin.z);
            wavefrontQueue[base+4]=asuint(scattered.x);
            wavefrontQueue[base+5]=asuint(scattered.y);
            wavefrontQueue[base+6]=asuint(scattered.z);
#ifdef RT_WAVEFRONT_TRANSPORT
            wavefrontQueue[base+7]=asuint(m.color.x);
            wavefrontQueue[base+8]=asuint(m.color.y);
            wavefrontQueue[base+9]=asuint(m.color.z);
            wavefrontQueue[base+10]=bounceRng;
#endif
#endif
        }
    }
#ifdef RT_WAVEFRONT_GROUP_APPEND
    uint waveCount=WaveActiveCountBits(appendQueueRay);
    uint waveBase=0;
    if(waveCount!=0 && WaveIsFirstLane()) InterlockedAdd(counters[0],waveCount,waveBase);
    waveBase=WaveReadLaneFirst(waveBase);
    if(appendQueueRay) {
        uint queueIndex=waveBase+WavePrefixCountBits(appendQueueRay);
        uint base=queueIndex*11;
        wavefrontQueue[base]=pixel;
        wavefrontQueue[base+1]=asuint(queuedOrigin.x);
        wavefrontQueue[base+2]=asuint(queuedOrigin.y);
        wavefrontQueue[base+3]=asuint(queuedOrigin.z);
        wavefrontQueue[base+4]=asuint(queuedDirection.x);
        wavefrontQueue[base+5]=asuint(queuedDirection.y);
        wavefrontQueue[base+6]=asuint(queuedDirection.z);
        wavefrontQueue[base+7]=asuint(queuedThroughput.x);
        wavefrontQueue[base+8]=asuint(queuedThroughput.y);
        wavefrontQueue[base+9]=asuint(queuedThroughput.z);
        wavefrontQueue[base+10]=queuedRng;
    }
#endif
    outputImage[pixel]=result;
}

[numthreads(64,1,1)]
void wavefrontBounceShade(uint3 id : SV_DispatchThreadID) {
    uint queueIndex=id.x;
    uint queueCount=counters[0];
#ifdef RT_WAVEFRONT_QUEUE_SECOND
    queueCount=counters[1];
#endif
    if(queueIndex>=queueCount) return;
    uint base=queueIndex*7;
#ifdef RT_WAVEFRONT_TRANSPORT
    base=queueIndex*11;
#endif
#ifdef RT_WAVEFRONT_QUEUE_SECOND
    base=dimensions.x*dimensions.y*11+queueIndex*11;
#endif
    uint pixel=wavefrontQueue[base];
    float3 origin=float3(asfloat(wavefrontQueue[base+1]),asfloat(wavefrontQueue[base+2]),
                         asfloat(wavefrontQueue[base+3]));
    float3 direction=float3(asfloat(wavefrontQueue[base+4]),asfloat(wavefrontQueue[base+5]),
                            asfloat(wavefrontQueue[base+6]));
    Hit h=intersect(origin,direction,1e-6,1e30,false);
#ifdef RT_WAVEFRONT_TRANSPORT
    float3 contribution=0;
    if(h.found && h.t>2e-5) {
        Material m=materials[h.material];
#ifdef RT_WAVEFRONT_DEPTH3
        if(m.kind==0 || m.kind==1) {
            float3 normal=dot(h.n,-direction)>0 ? h.n : -h.n;
            float3 scattered;
            uint rng=wavefrontQueue[base+10];
            if(m.kind==1) scattered=reflect(direction,normal);
            else {
                float su=random(rng),sv=random(rng);
                scattered=cosineSample(normal,su,sv);
            }
            float3 nextRayOrigin=offsetPoint(origin+direction*h.t,h.n,scattered);
            uint nextIndex;
            InterlockedAdd(counters[1],1,nextIndex);
            uint nextBase=dimensions.x*dimensions.y*11+nextIndex*11;
            wavefrontQueue[nextBase]=pixel;
            wavefrontQueue[nextBase+1]=asuint(nextRayOrigin.x);
            wavefrontQueue[nextBase+2]=asuint(nextRayOrigin.y);
            wavefrontQueue[nextBase+3]=asuint(nextRayOrigin.z);
            wavefrontQueue[nextBase+4]=asuint(scattered.x);
            wavefrontQueue[nextBase+5]=asuint(scattered.y);
            wavefrontQueue[nextBase+6]=asuint(scattered.z);
            wavefrontQueue[nextBase+7]=asuint(asfloat(wavefrontQueue[base+7])*m.color.x);
            wavefrontQueue[nextBase+8]=asuint(asfloat(wavefrontQueue[base+8])*m.color.y);
            wavefrontQueue[nextBase+9]=asuint(asfloat(wavefrontQueue[base+9])*m.color.z);
            wavefrontQueue[nextBase+10]=rng;
        } else if(m.kind==3 && dot(h.n,-direction)>0) {
            contribution=float3(asfloat(wavefrontQueue[base+7]),asfloat(wavefrontQueue[base+8]),
                                asfloat(wavefrontQueue[base+9]))*m.color;
        }
#else
        if(m.kind==3 && dot(h.n,-direction)>0)
            contribution=float3(asfloat(wavefrontQueue[base+7]),asfloat(wavefrontQueue[base+8]),
                                asfloat(wavefrontQueue[base+9]))*m.color;
#endif
    }
#ifdef RT_WAVEFRONT_QUEUE_SECOND
    outputImage[pixel]=float4(outputImage[pixel].xyz+contribution,h.found && h.t>2e-5 ? h.t : 1e6);
#else
    outputImage[pixel]=float4(contribution,h.found && h.t>2e-5 ? h.t : 1e6);
#endif
#else
    float4 result=outputImage[pixel];
    result.w=h.found && h.t>2e-5 ? h.t : 1e6;
    outputImage[pixel]=result;
#endif
}
#endif
#endif

#ifdef RT_ISRR
#include "../include/image_rr.inc"
#elif defined(RT_VGF)
#include "../include/variance_tile.inc"
#endif
