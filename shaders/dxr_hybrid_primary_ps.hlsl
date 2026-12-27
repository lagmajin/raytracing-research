cbuffer Camera : register(b0) {
    float4 eye;
    float4 forward;
    float4 right;
    float4 up;
    float4 projection;
    float4 screen;
};

struct PSInput {
    float4 position : SV_POSITION;
    float3 worldPosition : WORLDPOS;
    nointerpolation uint primitive : PRIMITIVE;
    nointerpolation uint material : MATERIAL;
    nointerpolation float3 geometricNormal : NORMAL;
    nointerpolation float3 paramP : PARAMP;
    nointerpolation float3 paramU : PARAMU;
    nointerpolation float3 paramV : PARAMV;
    nointerpolation float2 uvBase : UVBASE;
    nointerpolation float2 uvU : UVU;
    nointerpolation float2 uvV : UVV;
    nointerpolation float3 normalBase : NORMALBASE;
    nointerpolation float3 normalU : NORMALU;
    nointerpolation float3 normalV : NORMALV;
    float3 barycentrics : SV_Barycentrics;
};

struct PSOutput {
    uint primitive : SV_Target0;
    float rayDistance : SV_Target1;
    float4 worldPosition : SV_Target2;
    float4 normal : SV_Target3;
    uint material : SV_Target4;
    float4 geometricNormal : SV_Target5;
    float2 uv : SV_Target6;
};

PSOutput main(PSInput input) {
    PSOutput output;
    float2 ndc = float2(2.0 * input.position.x / screen.x - 1.0,
                        1.0 - 2.0 * input.position.y / screen.y);
    float3 ray = normalize(forward.xyz + right.xyz * (ndc.x * projection.x)
                         + up.xyz * (ndc.y * projection.x / projection.y));
    float3 geometricNormal = normalize(input.geometricNormal);
    float denominator = dot(geometricNormal, ray);
    float distance = dot(geometricNormal, input.worldPosition - eye.xyz) / denominator;
    float3 position = eye.xyz + ray * distance;
    float3 offset = position - input.paramP;
    float uu = dot(input.paramU, input.paramU);
    float uv = dot(input.paramU, input.paramV);
    float vv = dot(input.paramV, input.paramV);
    float wu = dot(offset, input.paramU);
    float wv = dot(offset, input.paramV);
    float determinant = uu * vv - uv * uv;
    float a = (wu * vv - wv * uv) / determinant;
    float b = (wv * uu - wu * uv) / determinant;
    float3 shadingNormal = normalize(input.normalBase + a * input.normalU + b * input.normalV);
    float2 texcoord = input.uvBase + a * input.uvU + b * input.uvV;
    bool edgeFallback = min(input.barycentrics.x,
                            min(input.barycentrics.y, input.barycentrics.z)) < 1.0e-5;
    bool planeFallback = abs(denominator) < 1.0e-8 || !(distance > 0.0) || !isfinite(distance) ||
                         !(abs(determinant) > 1.0e-20) || !all(isfinite(shadingNormal)) || !all(isfinite(texcoord));
    bool fallback = edgeFallback || planeFallback;
    output.primitive = fallback ? 0xffffffffu : input.primitive + 1u;
    output.rayDistance = fallback ? 0.0 : distance;
    output.worldPosition = float4(fallback ? 0.0 : position,
                                  edgeFallback ? 2.0 : (planeFallback ? 3.0 : 1.0));
    output.normal = float4(fallback ? 0.0 : shadingNormal, fallback ? 0.0 : 1.0);
    output.material = fallback ? 0xffffffffu : input.material + 1u;
    output.geometricNormal = float4(fallback ? 0.0 : geometricNormal, fallback ? 0.0 : 1.0);
    output.uv = fallback ? 0.0 : texcoord;
    return output;
}
