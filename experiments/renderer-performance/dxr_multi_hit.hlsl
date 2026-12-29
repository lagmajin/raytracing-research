// Reuse the inline renderer's root bindings, camera and scene AS.
#define main unusedRenderer
#include "../../shaders/pathtrace.hlsl"
#undef main
#if MH_MODE <= 12
#define MH_K 1
#else
#define MH_K (4 << (MH_MODE-13))
#endif
bool beforeHit(uint2 a,uint2 b) { return a.x<b.x || (a.x==b.x && a.y<b.y); }

[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID) {
    if(any(id.xy>=dimensions.xy)) return;
    float x=(2*(float(id.x)+.5)/float(dimensions.x)-1)*lens.x;
    float y=(1-2*(float(id.y)+.5)/float(dimensions.y))*lens.x/lens.y;
    RayDesc ray;
    ray.Origin=eye.xyz;
    ray.Direction=normalize(forward.xyz+right.xyz*x+up.xyz*y);
    ray.TMin=1e-6;
    ray.TMax=1e30;
    uint pixel=id.y*dimensions.x+id.x;
    uint2 cursor=0, digest=0;
    uint n=0;
    for(uint pass=0;pass<=128;++pass) {
        uint2 hits[MH_K];
        uint used=0;
        bool more=false;
#if MH_MODE == 11
        // Conventional closest-hit restart loses coincident surfaces.
        RayQuery<RAY_FLAG_FORCE_OPAQUE> q;
        q.TraceRayInline(world,0,255,ray);
        while(q.Proceed()) {}
        if(q.CommittedStatus()==COMMITTED_TRIANGLE_HIT) {
            hits[0]=uint2(asuint(q.CommittedRayT()),faceSlot(q.CommittedInstanceID(),q.CommittedPrimitiveIndex()));
            used=1;
            more=true;
            ray.TMin=asfloat(hits[0].x+1);
        }
#else
        RayQuery<RAY_FLAG_FORCE_NON_OPAQUE> q;
        q.TraceRayInline(world,0,255,ray);
        while(q.Proceed()) {
            if(q.CandidateType()!=CANDIDATE_NON_OPAQUE_TRIANGLE) continue;
            uint2 e=uint2(asuint(q.CandidateTriangleRayT()),faceSlot(q.CandidateInstanceID(),q.CandidatePrimitiveIndex()));
            if(!beforeHit(cursor,e)) continue;
            uint j=0;
            while(j<used) {
                if(!beforeHit(hits[j],e)) break;
                ++j;
            }
            if(j<used) { if(all(hits[j]==e)) continue; }
            if(used==MH_K) more=true;
            if(j==MH_K) continue;
            used=min(used+1,(uint)MH_K);
            for(uint k=used-1;k>j;--k) hits[k]=hits[k-1];
            hits[j]=e;
        }
#endif
        for(uint h=0;h<used;++h) {
            cursor=hits[h];
            digest=(digest^cursor)*16777619u;
            ++n;
        }
        if(!more) {
            outputImage[pixel]=float4(n,digest&0xffffffu,1);
            return;
        }
    }
    outputImage[pixel]=float4(16777215,0,0,1); // audit fails on overflow
}
