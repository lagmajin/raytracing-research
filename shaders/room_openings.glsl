// Only v2 Classroom exports set a positive mixture weight. The two
// YZ rectangles are stored after all material textures. Guide towards
// the large exterior window; allow sky misses through either opening.
vec4 windowCorner(int slot) { return texels[texels.length()-4+2*slot]; }
vec2 windowSize(int slot) { return texels[texels.length()-3+2*slot].xy; }
bool windowEnabled() {
    return texels.length()>=4 && texels[texels.length()-3].w==1. &&
           windowCorner(0).w>0. && windowCorner(0).w<=.5;
}
bool crossesWindow(vec3 p,vec3 d,int slot,out float t) {
    vec4 a=windowCorner(slot);
    t=0.;
    if(abs(d.x)<1e-7) return false;
    t=(a.x-p.x)/d.x;
    vec2 uv=p.yz+t*d.yz-a.yz;
    return t>=-2.e-5 && all(greaterThanEqual(uv,vec2(0))) &&
           all(lessThanEqual(uv,windowSize(slot)));
}
float windowShare(vec3 p,vec3 n,MaterialData m) {
    if(!windowEnabled() || m.kind!=0u || (roomFlags()&128u)!=0u) return 0.;
    vec4 a=windowCorner(0);
    vec3 d=a.xyz+vec3(0,windowSize(0)*.5)-p;
    if(d.x<.05) return 0.;
#ifdef RT_ROOM_DAY
    // Give diffuse paths near the opening a larger guide probability.
    float share=mix(a.w,.32,clamp(1.-d.x*.25,0.,1.));
    return share*max(0.,dot(n,normalize(d)));
#else
    return a.w*max(0.,dot(n,normalize(d)));
#endif
}
float windowPdf(float bsdf,vec3 p,vec3 d,float share) {
    if(share==0.) return bsdf;
    vec2 size=windowSize(0);
    float t;
    float pdf=crossesWindow(p,d,0,t) ? t*t/(size.x*size.y*abs(d.x)) : 0.;
    return mix(bsdf,pdf,share);
}
vec3 windowDirection(vec3 p,uint k) {
    vec2 s=vec2(uniform01(k^0xcac2681bu),uniform01(k^0x41fd9e51u));
    return normalize(windowCorner(0).xyz+vec3(0,windowSize(0)*s)-p);
}
