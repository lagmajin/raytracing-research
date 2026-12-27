#version 450

layout(location = 0) in vec3 worldPosition;
layout(location = 1) flat in vec3 worldGeometricNormal;
layout(location = 2) flat in uint materialId;
layout(location = 3) flat in uint primitiveId;
layout(location = 4) in vec3 barycentric;
layout(location = 5) flat in vec3 planePoint;
layout(location = 6) in vec3 worldShadingNormal;
layout(location = 7) in vec2 texcoord;
layout(location = 8) flat in vec3 basisU;
layout(location = 9) flat in vec3 basisV;
layout(location = 10) flat in vec3 normalBase;
layout(location = 11) flat in vec3 normalDeltaU;
layout(location = 12) flat in vec3 normalDeltaV;
layout(location = 13) flat in vec2 uvBase;
layout(location = 14) flat in vec2 uvDeltaU;
layout(location = 15) flat in vec2 uvDeltaV;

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
layout(location = 5) out vec4 outShadingNormal;
layout(location = 6) out vec4 outTexcoord;

void main() {
    const float edgeEpsilon = 1.0e-6;
    bool edge = min(min(barycentric.x, barycentric.y), barycentric.z) <= edgeEpsilon;
    float normalLength2 = dot(worldGeometricNormal, worldGeometricNormal);
    bool invalidPlane = normalLength2 < 1.0e-12;
    vec3 geometricNormal = invalidPlane ? vec3(0.0)
                                        : worldGeometricNormal * inversesqrt(normalLength2);
    vec3 position = worldPosition;
    bool planeFallback = false;
    if (camera.viewportMode.z > 0.5 && !edge) {
        vec2 pixel = gl_FragCoord.xy;
        float dx = (2.0 * pixel.x / camera.viewportMode.x - 1.0) * camera.eyeScale.w;
        float dy = (1.0 - 2.0 * pixel.y / camera.viewportMode.y)
                 * camera.eyeScale.w * camera.forwardAspect.w;
        vec3 ray = normalize(camera.forwardAspect.xyz + camera.right.xyz * dx + camera.up.xyz * dy);
        float denominator = dot(ray, geometricNormal);
        float t = dot(planePoint - camera.eyeScale.xyz, geometricNormal) / denominator;
        planeFallback = invalidPlane || abs(denominator) < camera.viewportMode.w
                     || isnan(t) || isinf(t) || t <= 0.0;
        if (!planeFallback)
            position = camera.eyeScale.xyz + ray * t;
    }
    vec3 offset = position - planePoint;
    float uu = dot(basisU, basisU);
    float uv = dot(basisU, basisV);
    float vv = dot(basisV, basisV);
    float wu = dot(offset, basisU);
    float wv = dot(offset, basisV);
    float determinant = uu * vv - uv * uv;
    bool invalidBasis = abs(determinant) < 1.0e-20 || isnan(determinant) || isinf(determinant);
    float a = invalidBasis ? 0.0 : (wu * vv - wv * uv) / determinant;
    float b = invalidBasis ? 0.0 : (wv * uu - wu * uv) / determinant;
    vec3 interpolatedNormal = normalBase + normalDeltaU * a + normalDeltaV * b;
    float shadingLength2 = dot(interpolatedNormal, interpolatedNormal);
    vec3 shadingNormal = shadingLength2 < 1.0e-12 ? geometricNormal
                                                  : interpolatedNormal * inversesqrt(shadingLength2);
    if (dot(shadingNormal, geometricNormal) < 0.0)
        shadingNormal = -shadingNormal;
    vec2 interpolatedUv = uvBase + uvDeltaU * a + uvDeltaV * b;
    vec2 footprint = max(abs(dFdx(interpolatedUv)), abs(dFdy(interpolatedUv)));
    bool fallback = edge || planeFallback || invalidBasis;
    outPosition = vec4(fallback ? vec3(0.0) : position,
                       edge ? 2.0 : ((planeFallback || invalidBasis) ? 3.0 : 1.0));
    outNormal = vec4(fallback ? vec3(0.0) : geometricNormal, fallback ? 0.0 : 1.0);
    outRayDistance = fallback ? 0.0 : length(position - camera.eyeScale.xyz);
    if (fallback) {
        // Hybrid consumers send edge or failed plane solves back to exact ray visibility.
        outMaterialId = 0xffffffffu;
        outPrimitiveId = 0xffffffffu;
        outShadingNormal = vec4(0.0);
        outTexcoord = vec4(0.0);
    } else {
        outMaterialId = materialId;
        outPrimitiveId = primitiveId;
        outShadingNormal = vec4(shadingNormal, 1.0);
        outTexcoord = vec4(interpolatedUv, footprint);
    }
}
