// Fused first spatial pass after temporal accumulation. All 64 invocations
// participate in both barriers, including misses and partial edge groups.
// The 3x3 footprint is clipped to the tile in every comparison variant.
#ifdef RR_GLSL
#define VF3 vec3
#define VF4 vec4
#define VU uvec2
#define VS shared
#define VB barrier()
#define VGLOBAL(p) imageLoad(outputImage,ivec2(p)).xyz
#define VSTORE(p,c) imageStore(outputImage,ivec2(p),vec4(c,1.))
#define VMEM memoryBarrierImage()
#define PACK(x) packHalf2x16(x)
#define UNPACK(x) unpackHalf2x16(x)
#else
#define VF3 float3
#define VF4 float4
#define VU uint2
#define VS groupshared
#define VB GroupMemoryBarrierWithGroupSync()
#define VGLOBAL(p) outputImage[(p).y*dimensions.x+(p).x].xyz
#define VSTORE(p,c) outputImage[(p).y*dimensions.x+(p).x]=float4(c,1.)
#define VMEM DeviceMemoryBarrier()
#define PACK(v) (f32tof16((v).x) | (f32tof16((v).y)<<16))
#define UNPACK(x) float2(f16tof32((x)&65535u),f16tof32((x)>>16u))
#endif
VS float vgY[64];
#if RT_VGF==3
VS VU vgGuide[64];
VF4 guideAt(uint i) { return VF4(UNPACK(vgGuide[i].x),UNPACK(vgGuide[i].y)); }
#else
VS VF4 vgGuide[64];
VF4 guideAt(uint i) { return vgGuide[i]; }
#endif
#if RT_VGF!=1
VS VF3 vgColor[64];
#endif
#ifdef RR_GLSL
void main() {
    VU p=gl_GlobalInvocationID.xy,dim=VU(imageSize(outputImage));
#else
[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID) {
    VU p=id.xy,dim=dimensions.xy;
#endif
    bool valid=p.x<dim.x && p.y<dim.y;
    if(valid) {
#ifdef RR_GLSL
        render119(ivec2(p));
#else
        render119(id);
#endif
    }
    uint i=(p.x&7u)+8u*(p.y&7u);
    vgY[i]=dot(rrColor,VF3(.2126,.7152,.0722));
#if RT_VGF==3
    vgGuide[i]=VU(PACK(frameGuide.xy),PACK(frameGuide.zw));
#else
    vgGuide[i]=frameGuide;
#endif
#if RT_VGF==1
    if(valid) { VSTORE(p,rrColor); }
    VMEM;
#else
    vgColor[i]=rrColor;
#endif
    VB;
    VF4 g=guideAt(i);
    VU lo=max(p,VU(1,1))-1u;
    lo=max(lo,p&~VU(7,7));
    VU hi=min(min(p+1u,p|VU(7,7)),dim-1u);
    VF3 total=rrColor;
    float weight=1.;
    if(valid && g.w>0.) {
        float mean=0., m2=0., count=0.;
        for(uint y=lo.y;y<=hi.y;y++) for(uint x=lo.x;x<=hi.x;x++) {
            float v=vgY[(x&7u)+8u*(y&7u)];
            mean+=v; m2+=v*v; count+=1.;
        }
        mean/=count;
        float invSigma=1./(.003+2.*sqrt(max(0.,m2/count-mean*mean)));
        for(uint y=lo.y;y<=hi.y;y++) for(uint x=lo.x;x<=hi.x;x++) {
            uint j=(x&7u)+8u*(y&7u);
            VF4 h=guideAt(j);
            if(j==i || h.w<=0.) continue;
            float nd=clamp(dot(g.xyz,h.xyz),0.,1.);
            float dz=abs(g.w-h.w)/max(.001,.02*g.w);
            float k=(x==p.x || y==p.y) ? .5 : .25;
            float w=k*exp2(-32.*(1.-nd)-dz-abs(vgY[i]-vgY[j])*invSigma);
#if RT_VGF==1
            total+=VGLOBAL(VU(x,y))*w;
#else
            total+=vgColor[j]*w;
#endif
            weight+=w;
        }
    }
#if RT_VGF==1
    VMEM;
    VB;
#endif
    if(valid) { VSTORE(p,total/weight); }
}
