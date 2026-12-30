// Identical 5x5 B-spline and range weights for direct and shared-memory paths.
cbuffer Filter : register(b0) { uint width,height,stepSize,source; }
RWStructuredBuffer<float4> pixels : register(u0);
#ifdef RT_TILE
groupshared float3 cache[24*24];
#endif
uint indexAt(int2 p) {
    int2 q=clamp(p,int2(0,0),int2(width,height)-1);
    return q.x+q.y*width;
}
float3 tap(int2 p,int2 local) {
#ifdef RT_TILE
    return cache[local.y*24+local.x];
#else
    return pixels[source+indexAt(p)].rgb;
#endif
}
[RootSignature("RootConstants(num32BitConstants=4,b0), UAV(u0)")]
[numthreads(16,16,1)]
void main(uint3 id:SV_DispatchThreadID,uint3 tid:SV_GroupThreadID,uint lane:SV_GroupIndex) {
    int border=2*int(stepSize);
    int2 center=int2(tid.xy)+border;
#ifdef RT_TILE
    int side=16+2*border;
    for(uint i=lane;i<uint(side*side);i+=256) {
        int2 q=int2(i%side,i/side);
        cache[q.y*24+q.x]=pixels[source+indexAt(int2(id.xy)-center+q)].rgb;
    }
    GroupMemoryBarrierWithGroupSync();
#endif
    if(id.x>=width || id.y>=height) return;
    float3 c=tap(id.xy,center);
    float3 luma=float3(.2126,.7152,.0722);
    float y0=dot(c,luma);
    float scale=1/(.015+.18*abs(y0));
    float3 sum=0;
    float norm=0;
    static const float kernel[5]={1,4,6,4,1};
    [unroll] for(int y=-2;y<=2;y++) {
        [unroll] for(int x=-2;x<=2;x++) {
            int2 off=int2(x,y)*int(stepSize);
            float3 v=tap(int2(id.xy)+off,center+off);
            float delta=(dot(v,luma)-y0)*scale;
            float w=kernel[x+2]*kernel[y+2]/(1+delta*delta);
            sum+=v*w;
            norm+=w;
        }
    }
    uint addr=id.y*width+id.x;
    pixels[width*height-source+addr]=float4(sum/norm,pixels[source+addr].w);
}
