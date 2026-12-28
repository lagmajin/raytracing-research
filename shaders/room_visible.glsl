// Stretch view to the unit hemisphere. Sample a spherical cap, then
// undo the stretch on its half-vector. Below-surface samples terminate.
bool lacquer(MaterialData m) { return m.finishData.w==kMissId; }
float coatChance(float v) { return .16+.44*pow(1.-clamp(v,0.,1.),5.); }
mat3 brush(MaterialData m,vec3 n,out vec2 alpha) {
    vec2 cfg=m.finishData.z==0u ? vec2(0) : texels[m.finishData.z+3u].yz;
    vec3 t=normalize(cross(abs(n.x)<.98?vec3(1,0,0):vec3(0,1,0),n));
    if(cfg.y!=0.) {
        float a=6.28318530718*cfg.y;
        t=t*cos(a)+cross(n,t)*sin(a);
    }
    float aspect=sqrt(1.-.9*clamp(cfg.x,0.,1.));
    alpha=clamp(m.emission.w*vec2(1./aspect,aspect),vec2(cfg.x==0.? .001:.025),vec2(1));
    return mat3(t,cross(n,t),n);
}
vec3 visibleDirection(MaterialData m,vec3 n,vec3 incident,vec2 u) {
    vec2 a;
    mat3 basis=brush(m,n,a);
    vec3 v=normalize((-incident*basis)*vec3(a,1));
    float z=1.-u.x*(1.+v.z), phi=6.28318530718*u.y;
    vec3 cap=vec3(vec2(cos(phi),sin(phi))*sqrt(max(0.,1.-z*z)),z);
    return reflect(incident,basis*normalize((v+cap)*vec3(a,1)));
}
// pi times BRDF without Fresnel, and reflected solid angle density.
vec2 visibleTerms(MaterialData m,vec3 n,vec3 v,vec3 l) {
    vec2 a;
    mat3 basis=brush(m,n,a);
    vec3 V=v*basis,L=l*basis;
    if(min(V.z,L.z)<=0.) return vec2(0);
    vec3 h=normalize(V+L)/vec3(a,1);
    float d=dot(h,h);
    float base=1./(a.x*a.y*d*d*(V.z+length(V*vec3(a,1))));
    return base*vec2(1./(L.z+length(L*vec3(a,1))),.15915494309);
}
