#version 450

layout(location = 0) in vec3 inPosition;
layout(location = 1) in vec3 inGeometricNormal;
layout(location = 2) in uint inMaterialId;
layout(location = 3) in uint inPrimitiveId;
layout(location = 4) in vec3 inBarycentric;
layout(location = 5) in vec3 inPlanePoint;
layout(location = 6) in vec3 inShadingNormal;
layout(location = 7) in vec2 inTexcoord;
layout(location = 8) in vec3 inBasisU;
layout(location = 9) in vec3 inBasisV;
layout(location = 10) in vec3 inNormalBase;
layout(location = 11) in vec3 inNormalDeltaU;
layout(location = 12) in vec3 inNormalDeltaV;
layout(location = 13) in vec2 inUvBase;
layout(location = 14) in vec2 inUvDeltaU;
layout(location = 15) in vec2 inUvDeltaV;

layout(push_constant) uniform Camera {
    vec4 eyeScale;
    vec4 forwardAspect;
    vec4 right;
    vec4 up;
    vec4 clip;
    vec4 viewportMode;
} camera;

layout(location = 0) out vec3 worldPosition;
layout(location = 1) flat out vec3 worldGeometricNormal;
layout(location = 2) flat out uint materialId;
layout(location = 3) flat out uint primitiveId;
layout(location = 4) out vec3 barycentric;
layout(location = 5) flat out vec3 planePoint;
layout(location = 6) out vec3 worldShadingNormal;
layout(location = 7) out vec2 texcoord;
layout(location = 8) flat out vec3 basisU;
layout(location = 9) flat out vec3 basisV;
layout(location = 10) flat out vec3 normalBase;
layout(location = 11) flat out vec3 normalDeltaU;
layout(location = 12) flat out vec3 normalDeltaV;
layout(location = 13) flat out vec2 uvBase;
layout(location = 14) flat out vec2 uvDeltaU;
layout(location = 15) flat out vec2 uvDeltaV;

void main() {
    vec3 relative = inPosition - camera.eyeScale.xyz;
    float cameraDepth = dot(relative, camera.forwardAspect.xyz);
    float ndcX = dot(relative, camera.right.xyz) / (cameraDepth * camera.eyeScale.w);
    float ndcY = dot(relative, camera.up.xyz) / (cameraDepth * camera.eyeScale.w * camera.forwardAspect.w);
    float nearPlane = camera.clip.x;
    float farPlane = camera.clip.y;
    float clipZ = farPlane / (farPlane - nearPlane) * cameraDepth
                - farPlane * nearPlane / (farPlane - nearPlane);
    // Vulkan divides clip coordinates by w before rasterization. Keep the
    // intended NDC coordinates by scaling x/y by cameraDepth here.
    gl_Position = vec4(ndcX * cameraDepth, -ndcY * cameraDepth, clipZ, cameraDepth);
    worldPosition = inPosition;
    worldGeometricNormal = inGeometricNormal;
    materialId = inMaterialId;
    primitiveId = inPrimitiveId;
    barycentric = inBarycentric;
    planePoint = inPlanePoint;
    worldShadingNormal = inShadingNormal;
    texcoord = inTexcoord;
    basisU = inBasisU;
    basisV = inBasisV;
    normalBase = inNormalBase;
    normalDeltaU = inNormalDeltaU;
    normalDeltaV = inNormalDeltaV;
    uvBase = inUvBase;
    uvDeltaU = inUvDeltaU;
    uvDeltaV = inUvDeltaV;
}
