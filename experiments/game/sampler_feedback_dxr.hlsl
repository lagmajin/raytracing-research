Texture2D<float4> textureData : register(t0);
RaytracingAccelerationStructure scene : register(t1);
FeedbackTexture2D<SAMPLER_FEEDBACK_MIN_MIP> feedback : register(u0);
RWStructuredBuffer<uint> hitStatus : register(u1);
SamplerState pointSampler : register(s0);

struct Payload { uint hit; };

[shader("raygeneration")]
void RayGen() {
    uint id=DispatchRaysIndex().x;
    RayDesc ray;
    ray.Origin=float3(id<5 ? 0 : 10,0,-1);
    ray.Direction=float3(0,0,1);
    ray.TMin=0; ray.TMax=2;
    Payload payload={0};
    TraceRay(scene,RAY_FLAG_FORCE_OPAQUE,0xff,0,1,0,ray,payload);
    hitStatus[id]=payload.hit;
}

[shader("closesthit")]
void ClosestHit(inout Payload payload, BuiltInTriangleIntersectionAttributes attr) {
    uint id=DispatchRaysIndex().x;
    float2 uv;
    float lod;
    switch(id) {
      case 0: uv=float2(.125,.125); lod=2; break;
      case 1: uv=float2(.125,.125); lod=1; break;
      case 2: uv=float2(.375,.125); lod=3; break;
      case 3: uv=float2(.625,.375); lod=0; break;
      case 4: uv=float2(.875,.875); lod=4; break;
      default: return;
    }
    feedback.WriteSamplerFeedbackLevel(textureData,pointSampler,uv,lod);
    payload.hit=1;
}

[shader("miss")]
void Miss(inout Payload payload) { payload.hit=0; }
