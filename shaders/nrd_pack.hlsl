#include "NRD.hlsli"

Texture2D<float4> rawAov : register(t0);
RWTexture2D<float4> diffuseInput : register(u0);
RWTexture2D<float4> specularInput : register(u1);
RWTexture2D<float4> normalRoughness : register(u2);
RWTexture2D<float> viewZInput : register(u3);
RWTexture2D<float2> motionInput : register(u4);

[numthreads(8, 8, 1)]
void main(uint3 dispatchId : SV_DispatchThreadID) {
    uint width, packedHeight;
    rawAov.GetDimensions(width, packedHeight);
    const uint height = packedHeight / 4;
    if (dispatchId.x >= width || dispatchId.y >= height) return;
    const int2 p = int2(dispatchId.xy);
    const float4 diffuse = rawAov.Load(int3(p, 0));
    const float4 specular = rawAov.Load(int3(p + int2(0, height), 0));
    const float4 normal = rawAov.Load(int3(p + int2(0, 2 * height), 0));
    const float4 guides = rawAov.Load(int3(p + int2(0, 3 * height), 0));
    const float diffuseHitDist = diffuse.a >= 1e5 ? 0.0 : diffuse.a;
    const float specularHitDist = specular.a >= 1e5 ? 0.0 : specular.a;
    diffuseInput[p] = RELAX_FrontEnd_PackRadianceAndHitDist(diffuse.rgb, diffuseHitDist, true);
    specularInput[p] = RELAX_FrontEnd_PackRadianceAndHitDist(specular.rgb, specularHitDist, true);
    normalRoughness[p] = NRD_FrontEnd_PackNormalAndRoughness(normal.xyz, normal.w,
                                                            guides.w < 0.0 ? 0.0 : guides.w);
    viewZInput[p] = guides.x;
    motionInput[p] = guides.yz;
}
