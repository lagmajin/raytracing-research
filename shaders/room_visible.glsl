// Stretch view to the unit hemisphere. Sample a spherical cap, then
// undo the stretch on its half-vector. Below-surface samples terminate.
bool lacquer(MaterialData m) { return m.finishData.w==kMissId; }
float coatChance(MaterialData m,float v) {
#ifdef RT_ROOM_TUNED
    if(m.coeff[1].w>=2.) return m.coeff[1].w==3.?0.:m.coeff[1].w==2.?.08:.18;
#endif
    return .16+.44*pow(1.-clamp(v,0.,1.),5.);
}
#ifdef RT_ROOM_GRAIN
#ifdef RT_ROOM_ADAPT
// SpecId 97 requests CPU preprocessing of the albedo alpha channel.
layout(constant_id=97) const uint packedGrain=1u;
#endif
vec2 grainUV(uint i) {
    uint word=i*vertexStrideWords+normalWord+3u;
    return vec2(vertexWords[word],vertexWords[word+1u]);
}
float grainLuma(MaterialData m,ivec2 p,ivec2 size) {
    p=wrapTexel(p,size);
    return dot(texels[m.textureOffset+uint(p.y*size.x+p.x)].rgb,vec3(.2126,.7152,.0722));
}
// Use the tangent to the albedo isoline as a local fiber estimate. Only
// lacquer has spare coefficients (conductors use them for compensation).
void prepareGrain(inout MaterialData m,uint tri,vec2 uv,vec3 n,vec3 original) {
    if(!lacquer(m)) return;
    m.coeff[0]=vec4(0);
    if(m.finishData.z==0u || texels[m.finishData.z+3u].y<=0.) return;
    vec3 t=cross(n,original); // procedural Bump already computed its gradient
    if(tri!=kMissId && min(m.textureWidth,m.textureHeight)>1u) {
        ivec2 size=ivec2(m.textureWidth,m.textureHeight);
        vec2 scale=m.uvTransform.xy*vec2(size);
        vec2 texel=fract(uv*m.uvTransform.xy+m.uvTransform.zw)*vec2(size)-.5;
        ivec2 p=ivec2(floor(texel));
        vec2 g;
#ifdef RT_ROOM_ADAPT
        if(packedGrain!=0u) {
            ivec2 r=wrapTexel(p,size);
            int bits=floatBitsToInt(texels[m.textureOffset+uint(r.y*size.x+r.x)].w);
            vec3 coeff=vec3(bitfieldExtract(bits,0,9),bitfieldExtract(bits,9,9),bitfieldExtract(bits,18,9));
            g=(coeff.xy+coeff.z*fract(texel).yx)*(exp2(float((bits>>27)-11))/255.);
        } else
#endif
        {
            float a=grainLuma(m,p,size),b=grainLuma(m,p+ivec2(1,0),size);
            float c=grainLuma(m,p+ivec2(0,1),size),d=grainLuma(m,p+1,size);
            g=vec2(b-a,c-a)+(a-b-c+d)*fract(texel).yx;
        }
        if(dot(g,g)>1.e-5) {
            vec3 x,y,z;
            trianglePositions(tri,triangles[tri],x,y,z);
            vec2 u=grainUV(3u*tri),v=grainUV(3u*tri+1u)-u,w=grainUV(3u*tri+2u)-u;
            // For P=x+s(y-x)+r(z-x), dL=0 along (ds,dr)=(Lr,-Ls).
            vec3 axis=(y-x)*dot(g*scale,w)-(z-x)*dot(g*scale,v);
            axis-=n*dot(axis,n);
            if(abs(v.x*w.y-v.y*w.x)>1.e-12 && dot(axis,axis)>1.e-18) t=axis;
        }
    }
    if(dot(t,t)>1.e-12) m.coeff[0]=vec4(normalize(t),1.);
}
#endif
mat3 brush(MaterialData m,vec3 n,out vec2 alpha) {
    vec2 cfg=m.finishData.z==0u ? vec2(0) : texels[m.finishData.z+3u].yz;
    vec3 t=normalize(cross(abs(n.x)<.98?vec3(1,0,0):vec3(0,1,0),n));
#ifdef RT_ROOM_GRAIN
    if(lacquer(m) && m.coeff[0].w>0.) t=m.coeff[0].xyz;
#endif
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
