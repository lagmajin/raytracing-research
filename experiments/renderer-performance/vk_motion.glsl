#version 460
#extension GL_EXT_ray_tracing : require
#ifdef MOTION
#extension GL_NV_ray_tracing_motion_blur : require
#endif
#ifdef CAMERA
layout(location=0) rayPayloadEXT uvec2 hit;
layout(push_constant) uniform Camera { uvec2 address; uint frame; } pc;
layout(std430,binding=0) buffer Output { uvec2 results[]; };
void main() {
    vec3 o=vec3((vec2(gl_LaunchIDEXT.xy)+vec2(.5,.25))/8.,2.);
    uint sampleIndex=pc.frame<18 ? pc.frame%9 : (gl_LaunchIDEXT.y*512+gl_LaunchIDEXT.x)%9;
    float t=float(sampleIndex)*.125;
    hit=uvec2(0);
#ifdef MOTION
    traceRayMotionNV(accelerationStructureEXT(pc.address),gl_RayFlagsOpaqueEXT,255,0,0,0,o,0.,vec3(0,0,-1),4.,t,0);
#else
    traceRayEXT(accelerationStructureEXT(pc.address),gl_RayFlagsOpaqueEXT,255,0,0,0,o,0.,vec3(0,0,-1),4.,0);
#endif
    results[pc.frame*512*512+gl_LaunchIDEXT.y*512+gl_LaunchIDEXT.x]=hit;
}
#else
layout(location=0) rayPayloadInEXT uvec2 hit;
void main() {
#ifdef CLOSEST
    hit=uvec2(gl_InstanceCustomIndexEXT,floatBitsToUint(gl_HitTEXT));
#else
    hit=uvec2(0);
#endif
}
#endif
