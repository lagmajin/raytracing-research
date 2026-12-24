RaytracingAccelerationStructure Scene : register(t0);
RWStructuredBuffer<uint> Results : register(u0);
cbuffer ProbeMode : register(b0) { uint Affine; };

[numthreads(8, 1, 1)]
void main(uint3 id : SV_DispatchThreadID)
{
    static const float2 points[8] = {
        float2(-0.6, -0.6), float2(0.6, -0.6), float2(0.0, 0.6),
        float2(-0.4, -0.4), float2(0.4, -0.4), float2(0.0, 0.4),
        float2(0.0, -0.34), float2(0.0, 0.8)
    };
    RayDesc ray;
    ray.Origin = float3(points[id.x], -1.0);
    ray.Direction = float3(0.0, 0.0, 1.0);
    ray.TMin = 0.0;
    ray.TMax = 2.0;
    RayQuery<RAY_FLAG_NONE, RAYQUERY_FLAG_ALLOW_OPACITY_MICROMAPS> query;
    query.TraceRayInline(Scene, RAY_FLAG_NONE, 0xff, ray);
    uint candidates = 0;
    while (query.Proceed()) {
        ++candidates;
        // The affine bake leaves threshold-crossing cells unknown. For this
        // probe alpha at vertices (0,1,2) is (0,1,0), hence alpha = bary.x.
        if (Affine != 0 && query.CandidateType() == CANDIDATE_NON_OPAQUE_TRIANGLE &&
            query.CandidateTriangleBarycentrics().x >= 0.35)
            query.CommitNonOpaqueTriangleHit();
    }
    Results[id.x] = (query.CommittedStatus() == COMMITTED_TRIANGLE_HIT ? 1u : 0u) | (candidates << 8);
}
