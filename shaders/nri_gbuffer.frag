#version 450

layout(location = 0) in vec3 worldPosition;
layout(location = 1) flat in vec3 worldNormal;
layout(location = 2) flat in uint materialId;
layout(location = 3) flat in uint primitiveId;
layout(location = 4) in vec3 barycentric;
layout(location = 5) flat in vec3 planePoint;

layout(push_constant) uniform Camera {
    vec4 eyeScale;
    vec4 forwardAspect;
    vec4 right;
    vec4 up;
    vec4 clip;
    vec4 viewportMode;
} camera;

layout(location = 0) out vec4 outPosition;
layout(location = 1) out vec4 outNormal;
layout(location = 2) out float outRayDistance;
layout(location = 3) out uint outMaterialId;
layout(location = 4) out uint outPrimitiveId;

void main() {
    const float edgeEpsilon = 1.0e-6;
    bool edge = min(min(barycentric.x, barycentric.y), barycentric.z) <= edgeEpsilon;
    float normalLength2 = dot(worldNormal, worldNormal);
    bool invalidPlane = normalLength2 < 1.0e-12;
    vec3 normal = invalidPlane ? vec3(0.0) : worldNormal * inversesqrt(normalLength2);
    vec3 position = worldPosition;
    bool planeFallback = false;
    if (camera.viewportMode.z > 0.5 && !edge) {
        vec2 pixel = gl_FragCoord.xy;
        float dx = (2.0 * pixel.x / camera.viewportMode.x - 1.0) * camera.eyeScale.w;
        float dy = (1.0 - 2.0 * pixel.y / camera.viewportMode.y)
                 * camera.eyeScale.w * camera.forwardAspect.w;
        vec3 ray = normalize(camera.forwardAspect.xyz + camera.right.xyz * dx + camera.up.xyz * dy);
        float denominator = dot(ray, normal);
        float t = dot(planePoint - camera.eyeScale.xyz, normal) / denominator;
        planeFallback = invalidPlane || abs(denominator) < camera.viewportMode.w
                     || isnan(t) || isinf(t) || t <= 0.0;
        if (!planeFallback)
            position = camera.eyeScale.xyz + ray * t;
    }
    bool fallback = edge || planeFallback;
    outPosition = vec4(position, edge ? 2.0 : (planeFallback ? 3.0 : 1.0));
    outNormal = vec4(normal, 1.0);
    outRayDistance = length(position - camera.eyeScale.xyz);
    if (fallback) {
        // Hybrid consumers send edge or failed plane solves back to exact ray visibility.
        outMaterialId = 0xffffffffu;
        outPrimitiveId = 0xffffffffu;
    } else {
        outMaterialId = materialId;
        outPrimitiveId = primitiveId;
    }
}
