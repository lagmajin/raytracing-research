// Post-process the temporal estimate. This is deliberately not fed back.
// The two image planes must not alias within a dispatch.
RWStructuredBuffer<float4> pixels : register(u0);
cbuffer Spatial : register(b0) {
    uint2 size;
    uint axis;        // 0: square, 1: horizontal, 2: vertical
    float inverse;    // 1 / (2 sigma_range^2)
};
[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID) {
    if(any(id.xy>=size)) return;
    uint stride=size.x*size.y;
    uint inputBase=axis==2 ? stride : 0;
    uint outputBase=stride-inputBase;
    uint k=id.y*size.x+id.x;
    float4 center=pixels[inputBase+k];
    float3 sum=0;
    float weight=0;
    int dx=axis==2 ? 0 : 2;
    int dy=axis==1 ? 0 : 2;
    [loop] for(int y=-dy;y<=dy;y++)
        [loop] for(int x=-dx;x<=dx;x++) {
            int2 q=int2(id.xy)+int2(x,y);
            if(any(q<0) || any(q>=int2(size))) continue;
            float3 value=pixels[inputBase+q.y*size.x+q.x].rgb;
            float3 d=value-center.rgb;
            float w=exp(-.5*float(x*x+y*y)-inverse*dot(d,d));
            sum+=value*w;
            weight+=w;
        }
    pixels[outputBase+k]=float4(sum/weight,center.w);
}
