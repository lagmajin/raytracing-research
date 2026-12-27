#version 450

layout(location = 0) in vec3 worldPosition;
layout(location = 1) flat in vec3 worldNormal;
layout(location = 2) flat in uint materialId;
layout(location = 3) flat in uint primitiveId;
layout(location = 4) in vec3 barycentric;

layout(push_constant) uniform Camera {
    vec4 eyeScale;
    vec4 forwardAspect;
    vec4 right;
    vec4 up;
    vec4 clip;
} camera;

layout(location = 0) out vec4 outPosition;
layout(location = 1) out vec4 outNormal;
layout(location = 2) out float outRayDistance;
layout(location = 3) out uint outMaterialId;
layout(location = 4) out uint outPrimitiveId;

void main() {
    const float edgeEpsilon = 1.0e-6;
    bool edge = min(min(barycentric.x, barycentric.y), barycentric.z) <= edgeEpsilon;
    outPosition = vec4(worldPosition, edge ? 2.0 : 1.0);
    outNormal = vec4(normalize(worldNormal), 1.0);
    outRayDistance = length(worldPosition - camera.eyeScale.xyz);
    if (edge) {
        // Hybrid consumers send raster-edge pixels back to exact ray visibility.
        outMaterialId = 0xffffffffu;
        outPrimitiveId = 0xffffffffu;
    } else {
        outMaterialId = materialId;
        outPrimitiveId = primitiveId;
    }
}
