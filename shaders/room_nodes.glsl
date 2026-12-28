// Scalar lattice noise and its spatial derivative. The shared gradient
// supplies Bump without tracing shifted rays or re-evaluating the graph.
layout(constant_id=96) const uint nodeEnabled=1u;
vec4 nodeNoise(vec3 p) {
    uvec3 cell=uvec3(ivec3(floor(p)));
    vec3 f=fract(p),s=f*f*(3.-2.*f),ds=6.*f*(1.-f);
    vec4 sum=vec4(0);
    for(uint i=0;i<8;i++) {
        uvec3 bit=(uvec3(i)>>uvec3(0,1,2))&1u;
        uvec3 h=(cell+bit)*uvec3(0x9e3779b9u,0x85ebca77u,0xc2b2ae3du);
        float v=float(scramble(h.x^h.y^h.z)>>8)*5.960464477539063e-8;
        vec3 w=mix(1.-s,s,vec3(bit)),d=ds*(2.*vec3(bit)-1.);
        sum+=v*vec4(d*w.yzx*w.zxy,w.x*w.y*w.z);
    }
    return sum;
}
#include "room_perlin.glsl"
vec4 nodeLut(uint base,float x) {
    float u=clamp(x,0.,1.)*255.;
    uint a=base+6u+uint(u);
    return mix(texels[a],texels[min(a+1u,base+261u)],fract(u));
}
void roomNodes(inout MaterialData m,vec3 p,vec2 uv,vec3 ng,vec3 incident,inout vec3 n,inout vec3 tint,bool indirect) {
#ifdef RT_ROOM_TUNED
    if(m.finishData.w==kMissId) m.coeff[1].w=0.;
#endif
    if(nodeEnabled==0u || m.finishData.z==0u || m.kind==4u) return;
    uint base=m.finishData.z-1u;
    vec4 noise=texels[base],lo=texels[base+1],hi=texels[base+2],effect=texels[base+3];
    vec3 freq=noise.x*vec3(noise.w,1,1);
    vec4 field=vec4(0);
    vec4 cfg=texels[base+4u],flags=vec4(0);
    if(cfg.x>0.) {
        flags=texels[base+5u];
#ifdef RT_ROOM_VISIBLE
        // Approximate a broad footprint by the center of normalized noise.
        if(indirect && flags.z>.5) field.w=.5;
        else
#endif
        field=gradientFbm(p,freq,noise.y,noise.z,cfg.x,flags.z>.5);
    } else {
        float a=1.,mass=0.;
        for(int i=0;i<=clamp(int(noise.y),0,4);i++) {
            field+=nodeNoise(p*freq)*vec4(freq,1.)*a;
            mass+=a;
            freq*=2.;
            a*=noise.z;
        }
        field/=mass;
    }
    float t=clamp((field.w-lo.w)/max(hi.w-lo.w,1e-6),0.,1.);
    vec3 pigment=mix(lo.rgb,hi.rgb,t);
    if(flags.x>.5) pigment=nodeLut(base,field.w).rgb;
    tint*=mix(vec3(1),pigment,effect.x);
    // Use the image luminance as well as the noise for varnished grain.
    float grain=dot(tint,vec3(.2126,.7152,.0722));
    if(m.kind==5u)
        m.emission.w=clamp(m.emission.w+effect.y*(t-.5)+effect.w*(.25-grain),.125,1.);
    if(flags.y>.5 && m.kind==5u) {
        float sourceValue=cfg.w>.5 ? bilinear(base+262u,ivec2(128),uv).x : field.w;
        float r=nodeLut(base,sourceValue).w;
        m.emission.w=clamp(r*r,.015,1.);
    }
#ifdef RT_ROOM_TUNED
    if(m.finishData.w==kMissId && flags.w>=2. && flags.w<=4.) {
        m.coeff[1].w=flags.w;
        tint=clamp(tint*(flags.w==2.?1.35:flags.w==3.?2.45:1.28),0.,1.);
        // Original glossy lobes are isotropic. No subsequent grain lookup.
        m.finishData.z=0u;
        m.emission.w=.1;
    }
#endif
    vec3 g=field.xyz*effect.z;
    g-=dot(g,n)*n;
    vec3 tilted=normalize(n-g*min(1.,.28/max(length(g),1e-6)));
    if(dot(tilted,ng)*dot(n,ng)>0. && dot(tilted,incident)*dot(n,incident)>0.) n=tilted;
}

// Lossless parallel pane in air. Sum the unpolarized intensity series
// separately for s and p. Ignore phase, thickness and lateral displacement.
float paneReflection(float ci,float ior) {
    float ct=sqrt(max(0.,1.-(1.-ci*ci)/(ior*ior)));
    float s=(ci-ior*ct)/(ci+ior*ct);
    float p=(ior*ci-ct)/(ior*ci+ct);
    return s*s/(1.+s*s)+p*p/(1.+p*p);
}
