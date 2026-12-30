// One group per 42-face CLAS. Mode 0 classifies, mode 1 writes COMPRESSED1.
ByteAddressBuffer vertices : register(t0);
StructuredBuffer<uint> ids : register(t1);
RWByteAddressBuffer outputData : register(u0);
#ifdef RT_DEVICE_CLAS
// Reconstruct grid positions in a bounded FP32 staging window.
cbuffer Params : register(b0) {
    uint faceCount, shift, pack, first;
    uint2 srcVA, indexVA, geometryVA, outputVA;
    uint capacity;
}
uint2 plusBytes(uint2 base, uint offset) {
    uint x=base.x+offset;
    return uint2(x,base.y+uint(x<base.x));
}
#else
cbuffer Params : register(b0) { uint faceCount, shift, pack, first; }
#endif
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
#ifdef RT_DEVICE_CLAS
[RootSignature("RootConstants(num32BitConstants=13,b0), SRV(t0), SRV(t1), UAV(u0)")]
#else
[RootSignature("RootConstants(num32BitConstants=4,b0), SRV(t0), SRV(t1), UAV(u0)")]
#endif
[numthreads(128,1,1)]
void main(uint3 group:SV_GroupID,uint lane:SV_GroupIndex) {
#ifdef RT_DEVICE_CLAS
    uint id=first+group.x;
#else
    uint id=pack ? ids[first+group.x] : group.x;
#endif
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
#ifdef RT_DEVICE_CLAS
    bool compressed=ids[id]!=0 && !reject && hi[0]-lo[0]<=65535 &&
        hi[1]-lo[1]<=65535 && hi[2]-lo[2]<=65535;
    uint dst=80*capacity+group.x*3024;
    if(compressed) {
        for(uint j=lane;j<count;j+=128)
            outputData.Store(dst+j*4,asuint(float(pos[j])/float(1u<<shift)));
    }
    if(!lane) {
        uint addr=80*group.x;
        uint2 vb=compressed ? plusBytes(outputVA,dst) : plusBytes(srcVA,offset*4);
        // D3D12_RTAS_OPERATION_BUILD_CLAS_FROM_TRIANGLES_ARGS
        outputData.Store4(addr,uint4(id,0,(count/9)|((count/3)<<16),0x80000000u));
        outputData.Store4(addr+16,uint4(0,(4u<<16)|12u,4u<<16,0));
        outputData.Store4(addr+32,uint4(vb,indexVA));
        outputData.Store4(addr+48,uint4(plusBytes(geometryVA,id*336),0,0));
        outputData.Store4(addr+64,0);
    }

#else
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
#endif
}
