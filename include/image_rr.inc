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
    if(valid && (side==0u || keep)) {
#ifdef RR_GLSL
        render119(ivec2(p));
#else
        render119(uint3(p,0));
#endif
    }
    if(side==0u) rrAnchor[pairId]=rrColor;
    RB;
    if(valid) {
        R3 c=rrColor;
        if(side!=0u && paired) {
            R3 a=rrAnchor[pairId];
            c=keep ? a+(c-a)*(4.0/float(RT_ISRR)) : a;
        }
        RSTORE(p,R4(c,1.0));
    }
}
