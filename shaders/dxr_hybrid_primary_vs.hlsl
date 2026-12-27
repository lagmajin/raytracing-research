cbuffer Camera : register(b0) {
    float4 eye;
    float4 forward;
    float4 right;
    float4 up;
    float4 projection; // tan(horizontal FOV/2), width/height, near, far
};

struct VSInput {
    float3 position : POSITION;
    uint primitive : PRIMITIVE;
};

struct VSOutput {
    float4 position : SV_POSITION;
    float3 worldPosition : WORLDPOS;
    nointerpolation uint primitive : PRIMITIVE;
};

VSOutput main(VSInput input) {
    VSOutput output;
    float3 relative = input.position - eye.xyz;
    float z = dot(relative, forward.xyz);
    float x = dot(relative, right.xyz);
    float y = dot(relative, up.xyz);
    float farPlane = projection.w;
    float nearPlane = projection.z;
    float clipZ = farPlane / (farPlane - nearPlane) * z
                - farPlane * nearPlane / (farPlane - nearPlane);
    output.position = float4(x / projection.x, y * projection.y / projection.x,
                             clipZ, z);
    output.worldPosition = input.position;
    output.primitive = input.primitive;
    return output;
}
