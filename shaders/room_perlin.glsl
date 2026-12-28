// 3D scalar fBM for ordinary finite coordinates, following Blender 4.3
// Cycles noise.h and util/hash.h. Differentiate the fade and corner dot
// products together. This is a separate implementation for GLSL.
uint mixStep(uint a,uint b,uint k) {
    return (a^b)-((b<<k)|(b>>(32u-k)));
}
vec3 latticeGradient(uvec3 cell) {
    uvec3 q=cell+0xdeadbf08u;
    q.z=mixStep(q.z,q.y,14u);
    q.x=mixStep(q.x,q.z,11u);
    q.y=mixStep(q.y,q.x,25u);
    q.z=mixStep(q.z,q.y,16u);
    q.x=mixStep(q.x,q.z,4u);
    q.y=mixStep(q.y,q.x,14u);
    uint i=mixStep(q.z,q.y,24u)&15u;
    vec3 a=i<8u?vec3(1,0,0):vec3(0,1,0);
    vec3 b=i<4u?vec3(0,1,0):((i&13u)==12u?vec3(1,0,0):vec3(0,0,1));
    return ((i&1u)==0u?a:-a)+((i&2u)==0u?b:-b);
}
vec4 gradientNoise(vec3 p) {
    p=p-trunc(p/100000.)*100000.+.5*step(vec3(1.e6),abs(p));
    vec3 f=fract(p);
    vec3 s=f*f*f*(f*(6.*f-15.)+10.);
    vec3 ds=30.*f*f*(f-1.)*(f-1.);
    uvec3 cell=uvec3(ivec3(floor(p)));
    vec4 sum=vec4(0);
    for(uint i=0u;i<8u;i++) {
        uvec3 offset=(uvec3(i)>>uvec3(0,1,2))&1u;
        vec3 g=latticeGradient(cell+offset);
        vec3 v=vec3(offset);
        float value=dot(g,f-v);
        vec3 w=mix(1.-s,s,v);
        float weight=w.x*w.y*w.z;
        vec3 grad=ds*(2.*v-1.)*w.yzx*w.zxy;
        sum+=vec4(weight*g+value*grad,value*weight);
    }
    return .982*sum;
}
vec4 gradientFbm(vec3 p,vec3 freq,float detail,float persistence,float lac,bool norm) {
    vec4 total=vec4(0);
    float weight=1.,mass=0.;
    detail=clamp(detail,0.,15.);
    for(int i=0;i<=int(ceil(detail));i++) {
        vec4 term=gradientNoise(p*freq)*vec4(freq,1.)*weight;
        if(float(i)>detail) {
            vec4 next=total+term;
            if(norm) return .5*mix(total/mass,next/(mass+weight),fract(detail))+vec4(0,0,0,.5);
            return total+fract(detail)*term;
        }
        total+=term;
        mass+=weight;
        weight*=persistence;
        freq*=lac;
    }
    return norm?.5*total/mass+vec4(0,0,0,.5):total;
}
