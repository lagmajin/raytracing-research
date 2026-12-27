cbuffer Camera : register(b0) {
    float4 eye;
    float4 forward;
    float4 right;
    float4 up;
    float4 projection;
};

struct PSInput {
    float4 position : SV_POSITION;
    float3 worldPosition : WORLDPOS;
    nointerpolation uint primitive : PRIMITIVE;
    float3 barycentrics : SV_Barycentrics;
};

struct PSOutput {
    uint primitive : SV_Target0;
    float viewDepth : SV_Target1;
};

PSOutput main(PSInput input) {
    PSOutput output;
    output.primitive = min(input.barycentrics.x,
                           min(input.barycentrics.y, input.barycentrics.z)) < 1.0e-5
        ? 0xffffffffu : input.primitive + 1u;
    output.viewDepth = dot(input.worldPosition - eye.xyz, forward.xyz);
    return output;
}
