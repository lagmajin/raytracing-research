// One group per 42-face CLAS. Mode 0 classifies, mode 1 writes COMPRESSED1.
ByteAddressBuffer vertices : register(t0);
StructuredBuffer<uint> ids : register(t1);
RWByteAddressBuffer outputData : register(u0);
cbuffer Params : register(b0) { uint faceCount, shift, pack, first; }
groupshared int lo[3], hi[3];
groupshared uint reject;
groupshared int pos[756];
groupshared float original[756];

int quant(float v) {
    float x=v*float(1u<<shift);
    if(!(abs(x)<=8388607.0)) { InterlockedOr(reject,1); return 0; }
    int t=int(x);
    return t+int(abs(x-float(t))>=.5)*(x<0?-1:1);
}
[RootSignature("RootConstants(num32BitConstants=4,b0), SRV(t0), SRV(t1), UAV(u0)")]
[numthreads(128,1,1)]
void main(uint3 group:SV_GroupID,uint lane:SV_GroupIndex) {
    uint id=pack ? ids[first+group.x] : group.x;
    uint count=min(42u,faceCount-id*42u)*18;
    uint offset=id*756u;
    if(lane<3) { lo[lane]=8388607; hi[lane]=-8388608; }
    if(!lane) reject=0;
    GroupMemoryBarrierWithGroupSync();
    for(uint j=lane;j<count;j+=128) {
        float value=asfloat(vertices.Load((offset+j)*4));
        if(!pack) original[j]=value;
        int x=quant(value);
        pos[j]=x;
        InterlockedMin(lo[j%3],x);
        InterlockedMax(hi[j%3],x);
    }
    GroupMemoryBarrierWithGroupSync();
    if(!pack && lane<count/9) {
        uint p=9*lane;
        float3 a=float3(original[p],original[p+1],original[p+2]);
        float3 b=float3(original[p+3],original[p+4],original[p+5]);
        float3 c=float3(original[p+6],original[p+7],original[p+8]);
        if(!(lane%2 && all(asuint(b)==asuint(c)))) {
            float3 u=b-a,v=c-a,n=cross(u,v);
            float stepSize=32.0/float(1u<<shift);
            if(dot(n,n)<=max(max(dot(u,u),dot(v,v)),dot(b-c,b-c))*stepSize*stepSize)
                InterlockedOr(reject,1);
        }
    }
    GroupMemoryBarrierWithGroupSync();
    if(!pack) {
        if(!lane) outputData.Store(id*4, uint(!reject && hi[0]-lo[0]<=65535 &&
            hi[1]-lo[1]<=65535 && hi[2]-lo[2]<=65535));
        return;
    }
    uint dst=group.x*1524u;
    if(!lane) outputData.Store3(dst,uint3(127-shift,255,15) |
        (uint3(lo[0],lo[1],lo[2])<<8));
    for(uint k=lane*2;k<count;k+=256) {
        uint x=pos[k]-lo[k%3],y=pos[k+1]-lo[(k+1)%3];
        outputData.Store(dst+12+k*2,x|(y<<16));
    }
}
