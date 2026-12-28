// Classroom point nodes store radiant intensity separately from the quad
// preview, so that paired timings use the exact same scene buffers.
bool radial(LightData l) { return l.normal.w>0.; }
vec3 intensity(LightData l) { return materials[uint(l.emission.w)].coeff[0].rgb; }
bool proxy(MaterialData m) { return m.kind==1u && m.coeff[0].w==1.; }
bool shadeMesh(MaterialData m) { return m.finishData.y==0xfffffffeu; }

// Thin scattering shell. Uncollided light plus a diffuse escape series
// after the first collision. Parameters are fitted, not measured.
float shell(float mu) {
    float straight=exp(-.34/max(.15,abs(mu)));
    const float albedo=.94, internal=.45;
    float scattered=albedo*(1.-internal)/(1.-internal*albedo);
    return mix(scattered,1.,straight);
}
vec3 shadeGlow(vec3 emission,vec3 n,vec3 ray) {
#ifdef RT_ROOM_SHELL
    return emission*shell(dot(n,ray));
#else
    return emission;
#endif
}
// Projected disk for visibility only. BRDF and falloff use the center.
vec3 softEndpoint(vec3 wi,float r,uint k) {
    vec3 axis=abs(wi.z)<.99 ? vec3(0,0,1) : vec3(1,0,0);
    vec3 t=normalize(cross(wi,axis));
    float phi=6.28318530718*uniform01(k);
    return r*sqrt(uniform01(k^0x3a91d017u))*(cos(phi)*t+sin(phi)*cross(wi,t));
}
