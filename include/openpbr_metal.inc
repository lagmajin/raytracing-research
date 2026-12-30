// Isotropic metallic endpoint, RGB Schlick approximation to conductor Fresnel.
#ifdef OPENPBR_GLSL
#define PB3 vec3
#else
#define PB3 float3
#endif
PB3 openPbrMetal(PB3 color,PB3 incident,PB3 wi) {
    float x=1.-sqrt(clamp(.5*(1.-dot(incident,wi)),0.,1.));
    float edge=x*x*x*x*x;
    return color*(1.-edge)+edge;
}
#undef PB3
