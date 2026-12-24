RaytracingAccelerationStructure Scene : register(t0);
RWStructuredBuffer<uint> Results : register(u0);
Texture2D<float> Alpha : register(t1);
SamplerState LinearSampler : register(s0);
cbuffer ProbeMode : register(b0) { uint Affine; uint Dense; uint Tiles; uint Wrap; };

[numthreads(8, 1, 1)]
void main(uint3 id : SV_DispatchThreadID)
{
    static const float2 points[8] = {
        float2(-0.6, -0.6), float2(0.6, -0.6), float2(0.0, 0.6),
        float2(-0.4, -0.4), float2(0.4, -0.4), float2(0.0, 0.4),
        float2(0.0, -0.34), float2(0.0, 0.8)
    };
    RayDesc ray;
    float2 rayXY;
    if(Affine==2) {
        uint side=Dense!=0 ? 128 : 16;
        uint probe=id.x%(side*side);
        float2 bary=(float2(probe%side,probe/side)+float2(.37,.61))/side;
        if(bary.x+bary.y>1) bary=1-bary;
        rayXY=float2(-1+2*bary.x+bary.y,-1+2*bary.y);
        uint tile=(id.x/(side*side))%(Tiles*Tiles);
        rayXY+=3*float2(tile%Tiles,tile/Tiles);
    } else rayXY=points[id.x];
    ray.Origin = float3(rayXY, -1.0);
    ray.Direction = float3(0.0, 0.0, 1.0);
    ray.TMin = 0.0;
    ray.TMax = 2.0;
#ifdef RT_PROBE_NO_OMM
    RayQuery<RAY_FLAG_NONE> query;
#else
    RayQuery<RAY_FLAG_NONE, RAYQUERY_FLAG_ALLOW_OPACITY_MICROMAPS> query;
#endif
    query.TraceRayInline(Scene, RAY_FLAG_NONE, 0xff, ray);
    uint candidates = 0;
    while (query.Proceed()) {
        ++candidates;
        // The affine bake leaves threshold-crossing cells unknown. For this
        // probe alpha at vertices (0,1,2) is (0,1,0), hence alpha = bary.x.
        if (Affine != 0 && query.CandidateType() == CANDIDATE_NON_OPAQUE_TRIANGLE) {
            float2 bary=query.CandidateTriangleBarycentrics();
            float2 uv=Wrap!=0 ? 2*bary+float2(.125,-.375) : bary;
            float alpha=Affine==2 ? Alpha.SampleLevel(LinearSampler,uv,0) : bary.x;
            if(alpha >= 0.35) query.CommitNonOpaqueTriangleHit();
        }
    }
    Results[id.x] = (query.CommittedStatus() == COMMITTED_TRIANGLE_HIT ? 1u : 0u) | (candidates << 8);
}
