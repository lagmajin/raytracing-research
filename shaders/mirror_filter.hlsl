// Post-process the temporal estimate. This is deliberately not fed back.
// The two image planes must not alias within a dispatch.
RWStructuredBuffer<float4> pixels : register(u0);
cbuffer Spatial : register(b0) {
    uint2 size;
    uint axis;        // 0: square, 1: horizontal, 2: vertical, 3/4: local Laplace/Gaussian, 5: tiled Laplace, 6/7: local horizontal/vertical, 8: standalone vertical
    float inverse;    // 1 / (2 sigma_range^2), or k for local filters
};
groupshared float3 tile[144];

uint reflected(int2 q) {
    q=max(q,-1-q);
    q=min(q,2*int2(size)-1-q);
    q=clamp(q,0,int2(size)-1);
    return q.y*size.x+q.x;
}

[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID,uint3 tid:SV_GroupThreadID,uint lane:SV_GroupIndex) {
    if(axis==5) {
        for(uint i=lane;i<144;i+=64) {
            int2 q=int2(id.xy-tid.xy)+int2(i%12,i/12)-2;
            tile[i]=pixels[reflected(q)].rgb;
        }
        GroupMemoryBarrierWithGroupSync();
    }
    if(any(id.xy>=size)) return;
    uint stride=size.x*size.y;
    uint inputBase=(axis==2 || axis==7) ? stride : 0;
    uint outputBase=stride-inputBase;
    uint k=id.y*size.x+id.x;
    float4 center=pixels[inputBase+k];
    float3 sum=0;
    float weight=0;
    if(axis>=3 && axis<=7) {
        // Center before accumulating moments to protect the small local variance.
        float3 first=0;
        float second=0;
        float invScale=0;
        int taps=axis>=6 ? 5 : 25;
        [unroll] for(int pass=0;pass<2;pass++) {
            [loop] for(int j=0;j<taps;j++) {
                int2 delta=int2(j%5,j/5)-2;
                if(axis==6) delta=int2(j-2,0);
                if(axis==7) delta=int2(0,j-2);
                float3 value;
                if(axis==5) value=tile[(tid.y+j/5)*12+tid.x+j%5];
                else value=pixels[inputBase+reflected(int2(id.xy)+delta)].rgb;
                float3 d=value-center.rgb;
                float r=dot(d,d);
                if(pass==0) {
                    first+=d;
                    second+=r;
                } else {
                    float ratio=r*invScale;
                    float w=exp(-.5*dot(float2(delta),float2(delta))-
                                (axis==4 ? .5*ratio : sqrt(ratio)));
                    sum+=value*w;
                    weight+=w;
                }
            }
            float3 mean=first/taps;
            float variance=max(0,second/taps-dot(mean,mean));
            invScale=rcp(max(1e-20,inverse*inverse*variance));
        }
        pixels[outputBase+k]=float4(sum/weight,center.w);
        return;
    }
    int dx=(axis==2 || axis==8) ? 0 : 2;
    int dy=axis==1 ? 0 : 2;
    if(axis==9) {
        int2 pos=int2(id.xy);
        float3 h=pixels[reflected(pos-int2(1,0))].rgb-pixels[reflected(pos+int2(1,0))].rgb;
        float3 v=pixels[reflected(pos-int2(0,1))].rgb-pixels[reflected(pos+int2(0,1))].rgb;
        float gh=dot(h,h),gv=dot(v,v);
        // Keep the center when the preferred direction is ambiguous.
        dx=gh<gv ? 2 : 0;
        dy=gv<gh ? 2 : 0;
    }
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
