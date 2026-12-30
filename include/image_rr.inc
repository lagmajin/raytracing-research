// Kitchen full raster only. The first warp traces one member of each horizontal
// pair. The other warp takes the same independent survival decision for a tile.
// Keep signed HDR residuals. Clamping here would bias the estimator.
#ifdef RR_GLSL
#define R3 vec3
#define R4 vec4
#define RU uvec2
#define RH scramble
#define RB barrier()
#define RS shared
#define RSTORE(p,v) imageStore(outputImage,ivec2(p),v)
#else
#define R3 float3
#define R4 float4
#define RU uint2
#define RH hash
#define RB GroupMemoryBarrierWithGroupSync()
#define RS groupshared
#define RSTORE(p,v) outputImage[(p).y*dimensions.x+(p).x]=v
#endif
RS R3 rrAnchor[32];
#ifdef RT_RR_GRADIENT
RS uint rrRisk;
#endif
#ifdef RR_GLSL
void main() {
    RU tid=gl_GlobalInvocationID.xy;
    RU dim=RU(imageSize(outputImage));
#else
[numthreads(8,8,1)]
void main(uint3 id : SV_DispatchThreadID) {
    RU tid=id.xy,dim=dimensions.xy;
#endif
    uint lane=(tid.x&7u)+8u*(tid.y&7u);
    uint pairId=lane&31u;
    RU origin=tid&~RU(7u,7u);
    uint key=RH(origin.x+origin.y*dim.x+RH(uint(RT_TICKET119)^0xa92d538bu));
    uint side=lane>>5u;
    RU p=origin+RU((pairId%4u)*2u+(side^(key&1u)),pairId/4u);
    bool paired=(p.x^1u)<dim.x;
    bool keep=!paired || ((key>>8u)&3u)<uint(RT_ISRR);
    bool valid=p.x<dim.x && p.y<dim.y;
    uint slots=uint(RT_ISRR);
#ifdef RT_RR_ROWS
    // Frozen 64-pixel pilot mask for the 1920x1080 static experiment.
#ifdef RR_GLSL
    const uint mask[17]=uint[17](RT_RR_ROWS);
#else
    static const uint mask[17]={RT_RR_ROWS};
#endif
    if(dim.x!=1920u || dim.y!=1080u ||
       ((mask[min(origin.y>>6u,16u)]>>(origin.x>>6u))&1u)==0u) slots=4u;
    keep=!paired || ((key>>8u)&3u)<slots;
#endif
#ifdef RT_RR_GRADIENT
    // Only anchor samples enter the pilot. Never use the target residual
    // to decide whether to trace that same target.
    if(lane==0u) rrRisk=0u;
    if(valid && side==0u) {
#ifdef RR_GLSL
        render119(ivec2(p));
#else
        render119(uint3(p,0));
#endif
    }
    if(side==0u) rrAnchor[pairId]=rrColor;
    RB;
    if(side==0u && valid) {
        R3 luma=R3(.2126,.7152,.0722);
        float y=dot(rrColor,luma);
        uint j=pairId+((pairId&3u)==3u ? 0u : 1u);
        float dx=abs(y-dot(rrAnchor[j],luma));
        float dy=abs(y-dot(rrAnchor[pairId<28u ? pairId+4u : pairId],luma));
        float risk=max(dx,dy)/float(RT_RR_GRADIENT);
        uint level=(risk>.01 || y>1.) ? 4u : (risk>.003 ? 3u : 2u);
#ifdef RR_GLSL
        atomicMax(rrRisk,level);
#else
        InterlockedMax(rrRisk,level);
#endif
    }
    RB;
    slots=max(slots,rrRisk);
    keep=!paired || ((key>>8u)&3u)<slots;
    if(valid && side!=0u && keep) {
#else
    if(valid && (side==0u || keep)) {
#endif
#ifdef RR_GLSL
        render119(ivec2(p));
#else
        render119(uint3(p,0));
#endif
    }
#ifndef RT_RR_GRADIENT
    if(side==0u) rrAnchor[pairId]=rrColor;
    RB;
#endif
    if(valid) {
        R3 c=rrColor;
        if(side!=0u && paired) {
            R3 a=rrAnchor[pairId];
#ifdef RT_RR_ROWS
            if(slots<4u)
#endif
            c=keep ? a+(c-a)*(4.0/float(slots)) : a;
        }
        RSTORE(p,R4(c,1.0));
    }
}
