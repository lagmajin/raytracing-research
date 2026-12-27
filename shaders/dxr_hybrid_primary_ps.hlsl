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
    nointerpolation float3 planeNormal : NORMAL;
    float3 barycentrics : SV_Barycentrics;
};

struct PSOutput {
    uint primitive : SV_Target0;
    float rayDistance : SV_Target1;
    float4 worldPosition : SV_Target2;
    float4 normal : SV_Target3;
    uint material : SV_Target4;
};

PSOutput main(PSInput input) {
    PSOutput output;
    float2 ndc = float2(2.0 * input.position.x / screen.x - 1.0,
                        1.0 - 2.0 * input.position.y / screen.y);
    float3 ray = normalize(forward.xyz + right.xyz * (ndc.x * projection.x)
                         + up.xyz * (ndc.y * projection.x / projection.y));
    float3 planeNormal = normalize(input.planeNormal);
    float denominator = dot(planeNormal, ray);
    float distance = dot(planeNormal, input.worldPosition - eye.xyz) / denominator;
    bool fallback = min(input.barycentrics.x,
                        min(input.barycentrics.y, input.barycentrics.z)) < 1.0e-5
                 || abs(denominator) < 1.0e-8 || !(distance > 0.0) || !isfinite(distance);
    output.primitive = fallback ? 0xffffffffu : input.primitive + 1u;
    output.rayDistance = fallback ? 0.0 : distance;
    output.worldPosition = float4(fallback ? 0.0 : eye.xyz + ray * distance, fallback ? 2.0 : 1.0);
    output.normal = float4(fallback ? 0.0 : planeNormal, fallback ? 0.0 : 1.0);
    output.material = fallback ? 0xffffffffu : input.material + 1u;
    return output;
}
