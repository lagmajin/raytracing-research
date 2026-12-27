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
    uint material : MATERIAL;
    float3 geometricNormal : NORMAL;
    float3 paramP : PARAMP;
    float3 paramU : PARAMU;
    float3 paramV : PARAMV;
    float2 uvBase : UVBASE;
    float2 uvU : UVU;
    float2 uvV : UVV;
    float3 normalBase : NORMALBASE;
    float3 normalU : NORMALU;
    float3 normalV : NORMALV;
};

struct VSOutput {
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
    output.material = input.material;
    output.geometricNormal = input.geometricNormal;
    output.paramP = input.paramP;
    output.paramU = input.paramU;
    output.paramV = input.paramV;
    output.uvBase = input.uvBase;
    output.uvU = input.uvU;
    output.uvV = input.uvV;
    output.normalBase = input.normalBase;
    output.normalU = input.normalU;
    output.normalV = input.normalV;
    return output;
}
