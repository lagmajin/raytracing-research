Texture2D<float4> textureData : register(t0);
SamplerState pointSampler : register(s0);
FeedbackTexture2D<SAMPLER_FEEDBACK_MIN_MIP> feedback : register(u0);

[numthreads(8, 1, 1)]
void main(uint3 tid : SV_DispatchThreadID) {
    float2 uv;
    float lod;
    switch (tid.x) {
      case 0: uv=float2(.125,.125); lod=2; break;
      case 1: uv=float2(.125,.125); lod=1; break; // lower of two requests
      case 2: uv=float2(.375,.125); lod=3; break;
      case 3: uv=float2(.625,.375); lod=0; break;
      case 4: uv=float2(.875,.875); lod=4; break;
      default: return;
    }
    feedback.WriteSamplerFeedbackLevel(textureData,pointSampler,uv,lod);
}
