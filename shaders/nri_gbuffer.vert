#version 450

layout(location = 0) in vec3 inPosition;
layout(location = 1) in vec3 inNormal;
layout(location = 2) in uint inMaterialId;
layout(location = 3) in uint inPrimitiveId;
layout(location = 4) in vec3 inBarycentric;
layout(location = 5) in vec3 inPlanePoint;

layout(push_constant) uniform Camera {
    vec4 eyeScale;
    vec4 forwardAspect;
    vec4 right;
    vec4 up;
    vec4 clip;
    vec4 viewportMode;
} camera;

layout(location = 0) out vec3 worldPosition;
layout(location = 1) flat out vec3 worldNormal;
layout(location = 2) flat out uint materialId;
layout(location = 3) flat out uint primitiveId;
layout(location = 4) out vec3 barycentric;
layout(location = 5) flat out vec3 planePoint;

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
    worldNormal = inNormal;
    materialId = inMaterialId;
    primitiveId = inPrimitiveId;
    barycentric = inBarycentric;
    planePoint = inPlanePoint;
}
