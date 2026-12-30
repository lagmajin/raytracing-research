#define RT_ROSEN106 2
#include "../include/rosen106.inc"
#include "../include/openpbr_metal.inc"
// Portable shader ABI smoke target. Each two-float4 record holds
// UV + receiver offset and normal-incidence RGB + view/light dot.
RWStructuredBuffer<float4> records;
[numthreads(64,1,1)]
void main(uint3 id:SV_DispatchThreadID) {
    uint i=id.x*2;
    float4 x=records[i], color=records[i+1];
    float2 uv=x.xy;
    float pdf=warp106(guide106(float3(x.zw,1),float3(1,0,0),float3(0,1,0)),uv);
    records[i]=float4(uv,pdf,1/pdf);
    float z=clamp(color.w,-1.,1.);
    records[i+1]=float4(openPbrMetal(color.rgb,float3(0,0,-1),float3(sqrt(1-z*z),0,z)),1);
}
