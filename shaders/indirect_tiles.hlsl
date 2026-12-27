// Each group compares one tile from each of 4x4 screen regions. The pilot occupies the
// normal beauty plane and the slot table lives beyond its last pixel.
cbuffer Params : register(b0) {
    float4 camera[4];
    uint4 dimensions;
};
RWStructuredBuffer<float4> outputImage : register(u0);
groupshared float blocks[256];
groupshared float means[16];
groupshared float deviations[16];

[numthreads(256,1,1)]
void main(uint3 group : SV_GroupID, uint lane : SV_GroupIndex) {
    uint t=lane/16, b=lane%16;
    uint2 step=(dimensions.xy+63)/64;
    uint2 tile=group.xy+step*uint2(t%4,t/4);
    uint2 origin=tile*16+uint2(b%4,b/4)*4;
    uint2 size=dimensions.xy;
    float sum=0;
    [unroll] for(uint i=0;i<16;++i) {
        uint2 p=min(origin+uint2(i%4,i/4),size-1);
        sum+=max(0,dot(outputImage[p.y*size.x+p.x].xyz,float3(.2126,.7152,.0722)));
    }
    blocks[lane]=sum/16;
    GroupMemoryBarrierWithGroupSync();
    if(b==0) {
        float m=0, s=0;
        [unroll] for(uint j=0;j<16;++j) {
            float v=blocks[lane+j];
            m+=v; s+=v*v;
        }
        m/=16;
        means[t]=all(tile*16<size) ? m : -1;
        deviations[t]=sqrt(max(0,s/16-m*m));
    }
    GroupMemoryBarrierWithGroupSync();
    if(lane!=0) return;
    float ordered[16];
    uint valid=0, used=0;
    for(uint j=0;j<16;++j) {
        if(means[j]<0) used|=1u<<j;
        else {
            uint pos=valid;
            while(pos>0) {
                if(ordered[pos-1]<=means[j]) break;
                ordered[pos]=ordered[pos-1];
                --pos;
            }
            ordered[pos]=means[j];
            ++valid;
        }
    }
    float scale=max(1e-8,ordered[valid/2]);
    uint protectedTiles=0;
    float scores[16];
    uint slots[16];
    for(uint k=0;k<16;++k) {
        float m=max(0,means[k]);
        float contrast=min(.8,deviations[k]/(m+.15*scale));
        // A high-contrast tile may receive work but cannot donate it.
        if(deviations[k]>.20*(m+.05*scale)) protectedTiles|=1u<<k;
        scores[k]=min(3,m/scale)+12*contrast*contrast;
        slots[k]=2;
    }
    // Moving one slot from 2 to 1 costs E_low/2. Moving from 2 to 3
    // saves E_high/6. Exchange only when predicted savings exceed cost.
    for(uint pair=0;pair<valid/2;++pair) {
        uint lo=0, hi=0;
        float low=1e30, high=-1;
        for(uint j=0;j<16;++j) if(!(used&(1u<<j))) {
            if(!(protectedTiles&(1u<<j)) && scores[j]<low) { low=scores[j]; lo=j; }
            if(scores[j]>high) { high=scores[j]; hi=j; }
        }
        if(high<=3*low) break;
        slots[lo]=1; slots[hi]=3;
        used|=(1u<<lo)|(1u<<hi);
    }
    for(uint n=0;n<16;++n) if(means[n]>=0) {
        uint2 xy=group.xy+step*uint2(n%4,n/4);
        outputImage[size.x*size.y+xy.y*((size.x+15)/16)+xy.x]=float4(slots[n],0,0,0);
    }
}
